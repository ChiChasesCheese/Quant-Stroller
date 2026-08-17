"""Crisis-cost stress smoke on committed macro (no fornax required).

Builds a high-turnover demo book on SPX + a cash leg, prices it under
calm/alert/crisis spread multipliers driven by causal ``macro_risk_off_score``,
and prints the one-page report. Not a gate — metrics only.

Usage::

    uv run python research/crisis_cost_stress_e2e.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.macro.indicators import credit_spread_proxy, macro_risk_off_score, term_spread
from quant.risk.crisis_cost import CRISIS_SPREAD_MULTIPLIERS, crisis_cost_stress_report

ROOT = Path(__file__).resolve().parents[1]
MACRO = ROOT / "market_data" / "macro"


def _load(name: str) -> pd.Series:
    df = pd.read_csv(MACRO / f"{name}.csv", parse_dates=["date"])
    col = "value" if "value" in df.columns else "close"
    s = df.set_index("date")[col].astype(float).sort_index()
    idx = pd.DatetimeIndex(s.index)
    s.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return s


def main() -> None:
    spread = term_spread(_load("UST10Y"), _load("UST3M"))
    vix = _load("VIX")
    credit = credit_spread_proxy(_load("HYG"), _load("LQD"))
    score = macro_risk_off_score(spread, vix, credit)

    spx = _load("SPX").pct_change(fill_method=None)
    idx = score.dropna().index.intersection(spx.dropna().index)
    # Alternate SPX / cash each day → material turnover so spread stress is visible.
    weights = pd.DataFrame(0.0, index=idx, columns=["SPX", "CASH"])
    weights.iloc[::2, 0] = 1.0
    weights.iloc[1::2, 1] = 1.0
    asset_ret = pd.DataFrame({"SPX": spx.reindex(idx), "CASH": 0.0}, index=idx)

    rep = crisis_cost_stress_report(
        weights,
        asset_ret,
        score.reindex(idx),
        market="us.stock",
        scenario="central",
        book="demo_spx_flip",
    )
    print("multipliers (frozen):", CRISIS_SPREAD_MULTIPLIERS)
    print("is_kill_gate:", rep.is_kill_gate)
    print("survives_crisis (informational):", rep.survives_crisis)
    print("tier_days:\n", rep.tier_days.to_string())
    print("scenarios:\n", rep.scenarios.round(4).to_string())


if __name__ == "__main__":
    main()
