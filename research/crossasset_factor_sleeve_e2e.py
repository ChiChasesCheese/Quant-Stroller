"""Cross-asset factor sleeve — does DIVERSIFICATION rescue signals that individually fail DSR?

Why this experiment exists (the ledger's own diagnosis). Of the 343 REJECTs on record,
**321 die at ``deflated_sharpe``** — `data_quality` and `truncation_invariance` pass 100%
of the time. So the repo's problem is not dirty data or look-ahead: it is that every single
signal is individually too weak to survive multiple testing. Two prior campaigns closed the
obvious escape routes:

* **Parameter tuning cannot save a near-miss** (`research/logs/adhoc_near_miss_opt.py`,
  2026-07-26): every near-miss grid came back below its own baseline under honest costs.
* **Same-universe combination cannot diversify** (qs-kuuy, PR #503): 27 CN price-volume
  factors average |corr| 0.87; adding six different-driver factors moved it to 0.873
  (diversification ratio 1.07 ≈ zero). The stated conclusion was that orthogonal ingredients
  must come from *different asset classes*, not from the same stock universe.

That conclusion was never actually tested. This script tests it. Measured on the committed
factor library, same-mechanism factors ACROSS asset classes correlate **0.09-0.14**
(vs 0.87 within one universe) — see the printed correlation block. If pooled-risk
diversification is the missing ingredient, a cross-asset sleeve should clear the DSR bar
that its own components cannot.

Distinct from the existing factor-timing line (`quant.factortiming.allweather`,
`research/factor_timing_nagel/`), which asked whether factor weights can be **timed** with
predictors and found no increment outside US (dimension_ladder_report_zh.md). This asks the
orthogonal question: with **no timing at all** — static equal-weight or causal ERC — does
cross-asset pooling alone clear the bar? The factortiming line also never entered the
four-gate ledger; these are its first gated verdicts.

Honest construction, no sample-fitted choices:

* **Direction is a priori.** US Ken French ``*_HL`` spreads are mechanical Hi-minus-Lo, so
  each carries a published-anomaly sign (:data:`_US_PRIOR_SIGN`, citation per line). The
  CN/FX/CRYPTO libraries are already built directionally (``cn_stock_factors.py`` passes
  ``high_minus_low=False`` for reversal/low-vol/size; ``cross_market.py`` ranks on ``-ret`` /
  ``-std``), so they enter at +1. **Any factor without a published prior direction is
  dropped** (:data:`_NO_PRIOR`) rather than signed by its in-sample Sharpe.
* **No look-ahead.** Equal weight is static; ERC uses ``erc_weights`` whose weight at t
  solves on the trailing window through t-1. The truncation gate re-verifies causality.
* **Windows are data-determined, not chosen.** ``load_factor_library`` keeps complete rows
  only, and the ``common`` window is the computed date intersection of all three pools —
  nobody picks a start date.
* **n_trials: ten arms** (three pools x two schemes on the common window, plus four
  long-history reference arms), all declared up front in :data:`_ARMS` and all reported —
  no arm is dropped for looking bad. Each run charges ``n_trials=1`` and the shared
  ``family`` lets the ledger accumulate the total mechanically, so the last arm is judged
  against the whole search. :data:`_ARMS` also discloses the design revisions.

**What this can and cannot claim.** The factor legs are academic zero-cost series: the cost
charged here covers the *sleeve rotation* layer only, never the turnover inside each leg.
Every number is therefore an **upper bound** on a deployable book, and the deliverable is a
mechanism verdict (does cross-asset pooling clear DSR?) — not a tradable sleeve. A PASS here
would license the next step (rebuild the pool from tradable proxies and re-gate); it would
not itself be deployable. US HL deciles are full-market NYSE/AMEX/NASDAQ sorts, far above
propshop capacity, which is a second reason this is an upper bound.

    uv run python research/crossasset_factor_sleeve_e2e.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.data.factors.store import FactorReturnStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.factortiming import load_factor_library
from quant.portfolio.allocation import erc_weights

# --- a priori directions for the mechanical Ken French Hi-Lo decile spreads ----------------
# Each sign is the published anomaly direction, fixed BEFORE looking at any Sharpe here.
_US_PRIOR_SIGN: dict[str, int] = {
    "BEME_HL": +1,  # value: high B/M wins (Fama-French 1992)
    "EP_HL": +1,  # earnings yield (Basu 1977)
    "CFP_HL": +1,  # cashflow yield (Lakonishok-Shleifer-Vishny 1994)
    "DP_HL": +1,  # dividend yield
    "OP_HL": +1,  # profitability: robust wins (Novy-Marx 2013)
    "PRIOR_HL": +1,  # momentum 12-2 (Jegadeesh-Titman 1993)
    "INV_HL": -1,  # asset growth: high investment loses (Cooper-Gulen-Schill 2008)
    "BETA_HL": -1,  # BAB: high beta loses (Frazzini-Pedersen 2014)
    "NI_HL": -1,  # net share issuance: issuers lose (Pontiff-Woodgate 2008)
    "AC_HL": -1,  # accruals: high accruals lose (Sloan 1996)
    "VAR_HL": -1,  # low-volatility anomaly (Haugen-Baker 1991)
    "RESVAR_HL": -1,  # idiosyncratic vol (Ang-Hodrick-Xing-Zhang 2006)
    "ME_HL": -1,  # size: small wins (Banz 1981)
    "STREV_HL": -1,  # short-term reversal (Jegadeesh 1990)
    "LTREV_HL": -1,  # long-term reversal (DeBondt-Thaler 1985)
}

# Dropped for lack of a published prior direction (never signed by in-sample fit), plus the
# FF5+MOM columns that duplicate an HL spread under a different vendor recipe (SMB~ME_HL,
# HML~BEME_HL, MOM~PRIOR_HL, RMW~OP_HL, CMA~INV_HL) and the two non-factors.
_NO_PRIOR = (
    "MKT",  # market beta — not an anomaly; including it would make the sleeve beta-dominated
    "RF",  # risk-free rate, not a strategy
    "CNIDX_MEGA",  # SSE50 - CSI300: a style spread with no published direction
    "CNIDX_SZSH",  # SZI - SSEC: exchange spread, no published direction
    "CRYPTO_BTCALT",  # BTC - alts: no published direction
    "SMB",
    "HML",
    "MOM",
    "RMW",
    "CMA",
)

_ERC_WINDOW = 36  # months; the a-priori 3y covariance window, not searched

_POOLS: dict[str, tuple[str, ...]] = {
    "us": ("us.stock",),
    "x3": ("us.stock", "cn.stock", "fx.spot"),
    "x4": ("us.stock", "cn.stock", "fx.spot", "crypto.spot"),
}
_SCHEMES = ("ew", "erc")

#: Every pool must be judged on ONE sample or the comparison is confounded — a wider pool
#: also means a shorter history (crypto starts 2018), so "us beats x4" could just be "1963
#: beats 2018". The ``common`` window is the exact DATE INTERSECTION of all three pools
#: (computed, not hardcoded, so no pool gets even a few extra months), which makes pool
#: width the single difference across those six arms. This is the same confound the
#: factor-timing line flagged in dimension_ladder_report_zh.md (its low-dimension markets
#: were also *different* markets). The ``full`` arms run each pool's own maximal history
#: and answer a different question — is the common window simply too short? — so they are
#: reported alongside but never compared against the common-window arms.
#:
#: Design history, disclosed for honest trial accounting: v1 ran six arms on per-pool
#: windows (confounded); v2 added the common window; v3 (this) switched to the exact
#: intersection and added the x3 long-history arms. No arm was ever dropped for its result,
#: and every version was re-run in full — the ten arms below are the final design.
_ARMS: tuple[tuple[str, str, str], ...] = (
    *((pool, scheme, "common") for pool in _POOLS for scheme in _SCHEMES),
    # Long-history reference: us back to 1963, x3 back to its own start (no crypto, so it
    # reaches ~2007) — the direct test of whether the common window is sample-starved.
    ("us", "ew", "full"),
    ("us", "erc", "full"),
    ("x3", "ew", "full"),
    ("x3", "erc", "full"),
)

FAMILY = "crossasset_factor_sleeve"


def signed_library(markets: tuple[str, ...], window: str = "common") -> pd.DataFrame:
    """``date x factor_id`` panel of prior-signed factor returns for ``markets``.

    ``window='common'`` restricts to the date intersection of ALL pools so the arms differ
    only in pool width; ``'full'`` keeps this pool's own maximal history."""
    store = FactorReturnStore()
    panel = load_factor_library(store, markets, exclude=_NO_PRIOR)
    signs = pd.Series({c: _US_PRIOR_SIGN.get(c, 1) for c in panel.columns}, dtype=float)
    panel = panel.mul(signs, axis=1)
    return panel.reindex(_common_index()).dropna(how="all") if window == "common" else panel


def _common_index() -> pd.DatetimeIndex:
    """Dates observed in EVERY pool — computed so no pool silently gets a longer sample."""
    store = FactorReturnStore()
    idx: pd.Index | None = None
    for markets in _POOLS.values():
        pool_idx = load_factor_library(store, markets, exclude=_NO_PRIOR).index
        idx = pool_idx if idx is None else idx.intersection(pool_idx)
    assert idx is not None
    return pd.DatetimeIndex(idx).sort_values()


def _synthetic_close(panel: pd.DataFrame) -> pd.DataFrame:
    """Each factor's compounded NAV — the engine differences this back into its returns."""
    return (1.0 + panel).cumprod()


def _weights(panel: pd.DataFrame, scheme: str) -> pd.DataFrame:
    """Causal sleeve weights: static equal weight, or trailing-window ERC (lagged one period)."""
    if scheme == "ew":
        return pd.DataFrame(1.0 / panel.shape[1], index=panel.index, columns=panel.columns)
    return erc_weights(panel, window=_ERC_WINDOW).fillna(0.0)


def diversification_stats(panel: pd.DataFrame, weights: pd.DataFrame) -> dict[str, float]:
    """Average pairwise |corr| and the realized diversification ratio of the sleeve.

    Diversification ratio = weighted average component vol / sleeve vol. 1.0 = no
    diversification at all (the qs-kuuy same-universe result was 1.07)."""
    corr = panel.corr()
    off = corr.values[np.triu_indices_from(corr, 1)]
    w = weights.reindex(panel.index).fillna(0.0)
    sleeve = (w.shift(1) * panel).sum(axis=1, min_count=1).dropna()
    comp_vol = float((w.shift(1).abs() * panel.std()).sum(axis=1).reindex(sleeve.index).mean())
    ratio = comp_vol / float(sleeve.std()) if sleeve.std() > 0 else float("nan")
    return {
        "n_factors": panel.shape[1],
        "avg_abs_corr": float(np.abs(off).mean()),
        "max_abs_corr": float(np.abs(off).max()),
        "diversification_ratio": ratio,
    }


def _annualized_sharpe(returns: pd.Series) -> float:
    sd = float(returns.std())
    return float(returns.mean() / sd * np.sqrt(12)) if sd > 0 else float("nan")


def component_sharpes(panel: pd.DataFrame) -> pd.Series:
    """Standalone annualized Sharpe of each signed factor over the pool's common sample."""
    return panel.apply(_annualized_sharpe).sort_values(ascending=False)


def run_arm(pool: str, scheme: str, window: str, ledger_root: LedgerRoot) -> dict[str, Any]:
    markets = _POOLS[pool]
    panel = signed_library(markets, window)
    close = _synthetic_close(panel)
    weights = _weights(panel, scheme)

    stats = diversification_stats(panel, weights)
    comps = component_sharpes(panel)
    sleeve = (weights.shift(1) * panel).sum(axis=1, min_count=1).dropna()

    res = run_experiment(
        lambda bundle, _s=scheme: _weights(
            bundle["close"].pct_change(fill_method=None).fillna(0.0), _s
        ),
        {"close": close},
        family=FAMILY,
        lookback=_ERC_WINDOW,
        holding=1,  # monthly rebalance
        n_trials=1,  # ONE configuration; the ledger accumulates the family total
        ledger_root=ledger_root,
        exp_id=f"xasset_sleeve_{pool}_{scheme}_{window}",
        periods_per_year=12,
        market="us.stock",  # cost tier for the rotation layer (legs are academic gross series)
        cost_scenario="conservative",
    )

    print(f"\n{'=' * 88}")
    print(f"ARM {pool}/{scheme}/{window}  markets={'+'.join(markets)}")
    print(
        f"  sample {panel.index.min():%Y-%m} -> {panel.index.max():%Y-%m} "
        f"({len(panel)} months, {stats['n_factors']} factors)"
    )
    print(
        f"  avg|corr|={stats['avg_abs_corr']:.3f}  max|corr|={stats['max_abs_corr']:.3f}  "
        f"diversification ratio={stats['diversification_ratio']:.2f}"
    )
    print(
        f"  best single factor Sharpe {comps.iloc[0]:+.2f} ({comps.index[0]})  |  "
        f"median {comps.median():+.2f}  |  sleeve (gross) {_annualized_sharpe(sleeve):+.2f}"
    )
    print(format_report(res))

    return {
        "pool": pool,
        "scheme": scheme,
        "window": window,
        "markets": list(markets),
        "months": len(panel),
        "start": f"{panel.index.min():%Y-%m}",
        "end": f"{panel.index.max():%Y-%m}",
        **stats,
        "best_component_sharpe": float(comps.iloc[0]),
        "best_component": str(comps.index[0]),
        "median_component_sharpe": float(comps.median()),
        "sleeve_gross_sharpe": _annualized_sharpe(sleeve),
        "sleeve_net_sharpe": float(res.sharpe),
        "verdict": str(res.verdict),
        "gates": {g.name: str(g.severity) for g in res.gates},
        "dsr_prob": next(
            (float(g.detail["prob"]) for g in res.gates if g.name == "deflated_sharpe"),
            float("nan"),
        ),
    }


def main() -> None:
    ledger_root = LedgerRoot.canonical()
    print("Cross-asset factor sleeve — does diversification clear the DSR bar?")
    print(f"ledger: {ledger_root.path} ({ledger_root.scope})   family={FAMILY}")
    print(f"arms: {len(_ARMS)} declared up front, each charged n_trials=1 (ledger accumulates)")

    # The cross-asset correlation evidence that motivates the whole experiment.
    print(f"\n{'=' * 88}\nSame-mechanism correlation ACROSS asset classes (vs 0.87 within one)")
    full = signed_library(_POOLS["x4"])
    for mech, cols in {
        "momentum": ["PRIOR_HL", "CN_MOM12", "FX_MOM", "CRYPTO_MOM"],
        "reversal": ["STREV_HL", "CN_REV1", "FX_REV", "CRYPTO_REV"],
        "low-vol": ["VAR_HL", "CN_VOL12", "FX_LOWVOL", "CRYPTO_LOWVOL"],
    }.items():
        have = [c for c in cols if c in full.columns]
        if len(have) < 2:
            continue
        corr = full[have].corr()
        off = corr.values[np.triu_indices_from(corr, 1)]
        print(f"  {mech:9} {'/'.join(have):48} avg|corr|={np.abs(off).mean():.3f}")

    rows = [run_arm(p, s, w, ledger_root) for p, s, w in _ARMS]

    print(f"\n{'=' * 88}\nSUMMARY — all {len(_ARMS)} declared arms (none dropped)")
    print(
        f"{'arm':18} {'months':>7} {'nfac':>5} {'avg|c|':>7} {'divR':>6} "
        f"{'best1':>7} {'gross':>7} {'net':>7} {'DSR':>6}  verdict"
    )
    for r in rows:
        name = f"{r['pool']}/{r['scheme']}/{r['window']}"
        print(
            f"{name:18} {r['months']:>7} {int(r['n_factors']):>5} "
            f"{r['avg_abs_corr']:>7.3f} {r['diversification_ratio']:>6.2f} "
            f"{r['best_component_sharpe']:>+7.2f} {r['sleeve_gross_sharpe']:>+7.2f} "
            f"{r['sleeve_net_sharpe']:>+7.2f} {r['dsr_prob']:>6.2f}  {r['verdict']}"
        )
    print(
        "\nThe first six rows share ONE sample (2018-02 onward) so pool width is the only "
        "difference; the two 'full' rows are long-history reference, not a comparison."
    )

    out = Path("research/crossasset_factor_sleeve_results.json")
    out.write_text(json.dumps(rows, indent=2))
    print(f"\nwrote {out}")
    print(
        "\nUPPER BOUND: legs are academic zero-cost series; cost charged covers the sleeve "
        "rotation layer only, never turnover inside each leg."
    )


if __name__ == "__main__":
    main()
