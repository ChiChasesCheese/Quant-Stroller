"""Cross-sectional country momentum on the same 53-year index panel — pre-registered.

    scripts/fornax 'PYTHONPATH=src python research/deep_country_xs_momentum_e2e.py'

Why this axis, and why now
--------------------------
The campaign's own arithmetic (docs/guides/research-campaign-playbook.md §6c) says the deployment
bar is a **net Sharpe of 0.46** on 22.6 years of US data at one pre-registered trial — and that
almost nothing in the ledger reaches it, because the effect sizes being hunted are 0.3-0.6. The
one lever that moves the bar rather than the signal is sample length: at 53 years the bar falls to
**0.30** (0.44 once a family's existing search is charged). So the productive move is not another
sweep on a short window, it is **a different axis on the long panel**.

Time-series momentum (`research/deep_macro_trend_e2e.py`) already cleared the research gate on
this panel at Sharpe 0.606 but is blocked for deployment by decay (2010s = -0.11). Cross-sectional
momentum is a genuinely different bet on the same data: TS momentum asks "is this market rising?"
and can be all-long at once; XS momentum asks "which markets are rising *relative to the others*"
and is long/short by construction, so it carries far less directional beta and — the reason it is
worth a separate trial — **its drawdown clock is not the same one**. A decade that is bad for
"everything trends" is not automatically bad for "the leaders keep leading".

The pre-registration (fixed before the first run; no sweep)
----------------------------------------------------------
**Universe** — identical to the trend study, unchanged: one headline index per country/asset,
>=35 years, longest history wins (:data:`UNIVERSE`). Re-using it verbatim matters — picking a
different basket for a second signal would be a hidden search dimension.

**Signal** — the textbook 12-1 cross-sectional momentum: rank markets by their trailing 12-month
return skipping the most recent month (the standard skip that avoids the short-term reversal),
long the top third and short the bottom third, each leg equal-risk by inverse volatility and the
book gross-normalized. Monthly rebalance. One specification, no parameters searched.

**Trial accounting** — recorded under the EXISTING family ``xs_momentum`` and charged its full
prior history (currently 10 cumulative trials), which raises the bar from 0.30 to ~0.44. A new
family name would have been cheaper and is exactly the kind of accounting dodge this campaign
spent its time removing: the conservative reading is that "rank a cross-section by 12-1 momentum"
is one research direction whether the cross-section is US stocks or country indices.

**Costs** — 3 bps per unit turnover, as in the trend study (liquid index future round trip).

What the numbers are NOT
-----------------------
The same three caveats as the trend study, and they are not weaker here: ``INDX`` series are price
indices rather than instruments (so this measures whether the premium exists, not whether we can
harvest it); everything is local currency, i.e. the FX-hedged futures equivalent; and closed-market
days are held flat but never counted into a volatility estimate.

One caveat is *new* and specific to a long/short country book: the short leg assumes index futures
can be sold, which is true for the large markets in the basket over most of the sample but was not
uniformly true in the earliest years for the smaller ones. A REJECT needs no excuse; a PASS would
owe a tradability check on the short leg before anyone sized it.

Annualisation (qs-p9ut, ``--annualise``) — same exp_id, 0 new trials
--------------------------------------------------------------------
The panel's index is the UNION of eleven markets' sessions, so it runs about 280 bars per
calendar year, not 252. Other markets' holidays are bars, and so are the Saturdays that Asian
markets traded until 1989-2001. The headline, the DSR benchmark conversion, the decade table, the
breakeven bar and the 2x-cost report are therefore annualised at ONE number measured from the
data: the scored OOS window's realised bars per calendar year
(:func:`quant.core.clock.realized_periods_per_year`). This is the convention qs-5sph set for
``deep_macro_trend_e2e``. ``--annualise 252`` reproduces the row recorded before the fix.
Re-judgement: ``research/pods/podAB_union_annualise/README.md``.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.clock import realized_periods_per_year
from quant.data.panel import cross_market_close_panel
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import precompute_experiment, run_experiment
from quant.experiment.ledger import LedgerRoot, family_history, load_ledger
from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

FAMILY = "xs_momentum"
EXP_ID = "deep_country_xs_mom_12_1"
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/deep_country_xs_momentum_results.json")
#: ``realised`` (qs-p9ut, the default) or ``252`` (the convention of the row recorded before it).
ANNUALISE = ("realised", "252")
LEGACY_PPY = 252

#: Identical to research/deep_macro_trend_e2e.py — re-used verbatim on purpose.
UNIVERSE: dict[str, str] = {
    "GSPC": "US equity",
    "N225": "Japan equity",
    "GDAXI": "Germany equity",
    "HSI": "Hong Kong equity",
    "KS11": "Korea equity",
    "TWII": "Taiwan equity",
    "AORD": "Australia equity",
    "GSPTSE": "Canada equity",
    "AEX": "Netherlands equity",
    "SPGSCI": "Commodities",
    "NYICDX": "US dollar",
}
MIN_YEARS = 35.0
LOOKBACK = 252  # 12-month formation
SKIP = 21  # skip the most recent month (short-term reversal guard)
VOL_WINDOW = 63
HOLDING = 21  # monthly rebalance
FEE_BPS = 3.0


def xs_momentum(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """12-1 cross-sectional momentum: long the top third, short the bottom third, equal risk.

    Causal: the formation window ends at ``t-1-SKIP`` and the volatility uses returns through
    ``t-1``, so the weight for ``t`` uses nothing unknown at the close of ``t-1``; the engine
    lags the whole book one further bar.
    """
    close = bundle["close"]
    traded = bundle["traded"].astype(bool)
    rets = close.pct_change(fill_method=None)
    vol = rets.where(traded).rolling(VOL_WINDOW, min_periods=VOL_WINDOW // 2).std().shift(1)

    formation = close.shift(1 + SKIP) / close.shift(1 + SKIP + LOOKBACK) - 1.0
    valid = formation.notna() & vol.notna() & (vol > 0)
    score = formation.where(valid)
    n = score.notna().sum(axis=1)
    # Ranks within each date; the top/bottom third by count, so the legs stay balanced as the
    # panel widens from 5 series in the 1970s to 11 today.
    rank = score.rank(axis=1, ascending=False)
    k = (n / 3.0).clip(lower=1).round()
    long_leg = rank.le(k, axis=0) & valid
    short_leg = rank.gt(n.sub(k), axis=0) & valid

    raw = (long_leg.astype(float) - short_leg.astype(float)) / vol
    raw = raw.where(np.isfinite(raw))
    gross = raw.abs().sum(axis=1).replace(0.0, np.nan)
    return raw.div(gross, axis=0).fillna(0.0)


def annualisation(index: pd.DatetimeIndex, convention: str = ANNUALISE[0]) -> int:
    """The ONE ``periods_per_year`` this study annualises at, for the scored window ``index``.

    ``realised``: bars per calendar year measured on ``index`` (qs-p9ut). ``252``: legacy."""
    if convention == "252":
        return LEGACY_PPY
    if convention != "realised":
        raise ValueError(f"annualise must be one of {ANNUALISE}, got {convention!r}")
    return realized_periods_per_year(index)


def _calendar_years(index: pd.Index) -> float:
    return float((index[-1] - index[0]).days) / 365.25


def _decade_table(returns: pd.Series, ppy: int) -> pd.DataFrame:
    """Sharpe by decade, every decade at the SAME scored-window ``ppy`` as the headline."""
    rows = []
    for decade, grp in returns.groupby((returns.index.year // 10) * 10):
        sd = float(grp.std())
        rows.append(
            {
                "decade": f"{int(decade)}s",
                "n_days": len(grp),
                "sharpe": float(grp.mean() / sd * np.sqrt(ppy)) if sd > 0 else float("nan"),
                "total_return": float((1 + grp).prod() - 1),
            }
        )
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("--ledger", default=None, help="SCRATCH ledger root (default: canonical)")
    ap.add_argument("--out", default=None, help=f"results JSON (default {OUT_JSON})")
    ap.add_argument(
        "--annualise",
        choices=ANNUALISE,
        default=ANNUALISE[0],
        help="realised = scored window's bars per calendar year (qs-p9ut); 252 = legacy",
    )
    args = ap.parse_args(argv)
    ledger = LedgerRoot.scratch(args.ledger) if args.ledger else LEDGER
    out = Path(args.out) if args.out else OUT_JSON

    print("=== universe (identical to the trend study, re-used verbatim) ===")
    close, traded, audit = cross_market_close_panel(list(UNIVERSE), min_years=MIN_YEARS)
    if close.empty:
        raise SystemExit(
            "the INDX exchange is not archived on this host — this study reads the fornax data "
            "zone (scripts/fornax 'PYTHONPATH=src python research/deep_country_xs_momentum_e2e.py')"
        )
    for code, info in audit.items():
        if info.get("kept"):
            print(f"  {code:8} {info['years']:5.1f}y  {info['start']} -> audit {info['audit']}")
    print(
        f"\npanel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}  "
        f"({_calendar_years(close.index):.1f} calendar years, union calendar)"
    )

    # Exactly the call the harness makes in stage B, so the 2x-cost report is charged the same.
    prior, sr_std = family_history(ledger, FAMILY, exclude_exp_id=EXP_ID)
    print(f"family {FAMILY!r} prior charge (excl. {EXP_ID}): {prior} trials (SR std {sr_std})")

    bundle = {"close": close, "traded": traded.astype(float)}
    common: dict[str, Any] = {
        "family": FAMILY,
        "arm": "strategy",
        "lookback": LOOKBACK + SKIP + VOL_WINDOW,
        "holding": HOLDING,
        "n_trials": 1,
        "exp_id": EXP_ID,
    }
    # qs-p9ut: measure the scored window first. Only the OOS index is read off this pass, and
    # the fold geometry does not depend on the annualisation.
    pre = precompute_experiment(
        xs_momentum, bundle, fee_bps=FEE_BPS, periods_per_year=LEGACY_PPY, **common
    )
    idx = pd.DatetimeIndex(pre.oos.index)
    ppy = annualisation(idx, args.annualise)
    bpy = (len(idx) - 1) / _calendar_years(idx)
    print(f"annualise={args.annualise}: periods_per_year {ppy} (scored window {bpy:.2f} bars/yr)")

    res = run_experiment(
        xs_momentum,
        bundle,
        fee_bps=FEE_BPS,
        periods_per_year=ppy,
        ledger_root=ledger,
        use_ledger_trials=True,
        **common,
    )
    row = load_ledger(ledger).query("exp_id == @EXP_ID").iloc[-1]
    print(f"verdict {res.verdict}  Sharpe {res.sharpe:+.3f}  MaxDD {res.detail['max_dd']:+.1%}")
    for g in res.gates:
        print(f"  {g.name:26} {g.severity.value:5} {g.message}")

    folds = res.detail.get("folds")
    fold_sharpes = [float(x) for x in folds.sharpes] if folds is not None else []
    worst = (
        {"idx": int(folds.worst_idx), "sharpe": fold_sharpes[folds.worst_idx]}
        if folds is not None and folds.worst_idx >= 0
        else None
    )
    oos = res.detail["oos_returns"]
    n_eff = int(row["n_trials_effective"])
    need = breakeven_sharpe(n_eff, len(oos), periods_per_year=ppy)
    gate_len = minimum_gate_length(n_eff, res.sharpe, periods_per_year=ppy) / ppy
    print(f"\nOOS record: {len(oos)} obs ({_calendar_years(oos.index):.1f} calendar years)")
    print(f"gate-required length at Sharpe {res.sharpe:.3f}: {gate_len:.1f}y")
    # The bar that actually applied: computed on the REALIZED OOS length, not the panel.
    print(f"real bar at {n_eff} trials: {need:.3f}  (measured {res.sharpe:.3f})")
    print("\n=== Sharpe by decade (the decay question — a different clock from TS momentum) ===")
    table = _decade_table(oos, ppy)
    print(table.to_string(index=False))

    # 2x cost (6 bps) on the same convention and the same charge — report only.
    pre2 = precompute_experiment(
        xs_momentum, bundle, fee_bps=2 * FEE_BPS, periods_per_year=ppy, **common
    )
    g2 = deflated_sharpe_gate(pre2.oos, n_eff, periods_per_year=ppy, trials_sr_std=sr_std)
    cost_2x = {
        "fee_bps": 2 * FEE_BPS,
        "sharpe": float(g2.detail.get("sharpe", float("nan"))),
        "dsr_prob": float(g2.detail.get("prob", float("nan"))),
        "gate": g2.severity.value,
    }
    print(f"2x cost: Sharpe {cost_2x['sharpe']:+.3f}  P(real) {cost_2x['dsr_prob']:.4f}")

    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=ppy)
    payload: dict[str, Any] = {
        "generated": datetime.now(tz=UTC).isoformat(),
        "exp_id": EXP_ID,
        "family": FAMILY,
        "universe": {k: v for k, v in UNIVERSE.items() if k in close.columns},
        "audit": audit,
        "annualisation": {
            "convention": args.annualise,
            "periods_per_year": ppy,
            "scored_bars_per_year": bpy,
        },
        "charge": {
            "prior_trials": int(prior),
            "trials_sr_std": sr_std,
            "n_trials_effective": n_eff,
            "required_sharpe": float(need),
        },
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "dsr_prob": float(row["dsr_prob"]),
        "max_dd": float(res.detail["max_dd"]),
        "cagr": float(metrics.cagr),
        "gates": {g.name: g.severity.value for g in res.gates},
        "fold_sharpes": fold_sharpes,
        "worst_fold": worst,
        "cost_2x": cost_2x,
        "decades": table.to_dict(orient="records"),
        "oos": {"start": str(idx[0].date()), "end": str(idx[-1].date()), "n_bars": len(idx)},
    }
    out.write_text(json.dumps(payload, indent=2, default=str))
    print(f"\nwrote {out}")
    return payload


if __name__ == "__main__":
    main()
