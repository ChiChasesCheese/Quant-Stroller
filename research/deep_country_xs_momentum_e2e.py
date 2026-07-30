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
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.panel import cross_market_close_panel
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, family_history
from quant.experiment.stats import breakeven_sharpe, minimum_gate_length

FAMILY = "xs_momentum"
LEDGER = LedgerRoot.canonical()
OUT_JSON = Path("research/deep_country_xs_momentum_results.json")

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


def _decade_table(returns: pd.Series) -> pd.DataFrame:
    rows = []
    for decade, grp in returns.groupby((returns.index.year // 10) * 10):
        sd = float(grp.std())
        rows.append(
            {
                "decade": f"{int(decade)}s",
                "n_days": len(grp),
                "sharpe": float(grp.mean() / sd * np.sqrt(252)) if sd > 0 else float("nan"),
                "total_return": float((1 + grp).prod() - 1),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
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
        f"({len(close) / 252:.1f}y union calendar)"
    )

    prior, sr_std = family_history(LEDGER, FAMILY)
    charged = prior + 1
    print(f"family {FAMILY!r} prior charge: {prior} trials (realized SR std {sr_std})")
    print(
        f"PLANNING estimate — at {charged} cumulative trials and the FULL PANEL "
        f"({len(close) / 252:.1f}y) the bar would be Sharpe "
        f"{breakeven_sharpe(charged, len(close)):.3f}; the gate scores the shorter OOS slice, so "
        f"the real bar is higher and is reported after the run\n"
    )

    res = run_experiment(
        xs_momentum,
        {"close": close, "traded": traded.astype(float)},
        family=FAMILY,
        arm="strategy",
        lookback=LOOKBACK + SKIP + VOL_WINDOW,
        holding=HOLDING,
        n_trials=1,
        fee_bps=FEE_BPS,
        periods_per_year=252,
        ledger_root=LEDGER,
        exp_id="deep_country_xs_mom_12_1",
        use_ledger_trials=True,
    )
    print(f"verdict {res.verdict}  Sharpe {res.sharpe:+.3f}  MaxDD {res.detail['max_dd']:+.1%}")
    for g in res.gates:
        print(f"  {g.name:26} {g.severity.value:5} {g.message}")

    oos = res.detail["oos_returns"]
    print(f"\nOOS record: {len(oos)} obs ({len(oos) / 252:.1f}y)")
    print(
        f"gate-required length at Sharpe {res.sharpe:.3f}: "
        f"{minimum_gate_length(charged, res.sharpe) / 252:.1f}y"
    )
    # The bar that actually applied: computed on the REALIZED OOS length, not the panel.
    print(
        f"real bar at {charged} trials x {len(oos) / 252:.1f}y OOS: "
        f"{breakeven_sharpe(charged, len(oos)):.3f}  (measured {res.sharpe:.3f})"
    )
    print("\n=== Sharpe by decade (the decay question — a different clock from TS momentum) ===")
    table = _decade_table(oos)
    print(table.to_string(index=False))

    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=252)
    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "universe": {k: v for k, v in UNIVERSE.items() if k in close.columns},
                "audit": audit,
                "charge": {"prior_trials": int(prior), "charged": int(charged)},
                "verdict": res.verdict,
                "sharpe": float(res.sharpe),
                "max_dd": float(res.detail["max_dd"]),
                "cagr": float(metrics.cagr),
                "gates": {g.name: g.severity.value for g in res.gates},
                "decades": table.to_dict(orient="records"),
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
