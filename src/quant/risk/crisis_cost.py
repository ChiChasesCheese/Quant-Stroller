"""Crisis cost stress — cost x macro_risk_state spread multipliers (report, not a kill gate).

Market-maker crisis behaviour is spreads widening 3-30x (or quotes going unlit). The static
``conservative`` cost_profile is "thin name + large clip", not "the same name in Mar-2020".
This module re-prices a promoted book's turnover drag under a priori spread multipliers driven
by the causal :func:`~quant.macro.indicators.macro_risk_off_score`:

* **calm** (score < 0.5) → 1x
* **alert** (0.5 ≤ score < 1) → 3x
* **crisis** (score ≥ 1, all three risk-off flags) → 10x

Only ``spread_bps`` is scaled; fee and impact stay fixed. The report answers "does NAV still
survive under crisis spreads?" — same spirit as capacity (F4): **report upper bound / stress,
never a promote kill gate** (``is_kill_gate=False`` always).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from quant.core.cost_model import CostScenario, cost_profile

# Frozen a priori — do not tune against any book (scout / ticket qs-g7i).
CRISIS_SPREAD_MULTIPLIERS: dict[str, float] = {
    "calm": 1.0,
    "alert": 3.0,
    "crisis": 10.0,
}

_SCENARIO_ROWS = ("base", "state_linked", "static_alert", "static_crisis")
_METRIC_COLS = ("sharpe", "total_return", "max_drawdown", "mean_spread_mult")


def crisis_spread_tier(risk_off_score: pd.Series) -> pd.Series:
    """Map causal ``macro_risk_off_score`` ∈ [0, 1] onto ``calm`` / ``alert`` / ``crisis``.

    Thresholds align with :func:`~quant.macro.indicators.macro_risk_state` (0.5) and the
    discrete flag mean {0, 1/3, 2/3, 1}: one-or-fewer flags stay calm; two → alert; all three
    → crisis. NaN scores stay NaN.
    """
    s = risk_off_score.astype(float)
    out = pd.Series(index=s.index, dtype=object)
    valid = s.notna()
    out.loc[valid & (s < 0.5)] = "calm"
    out.loc[valid & (s >= 0.5) & (s < 1.0)] = "alert"
    out.loc[valid & (s >= 1.0)] = "crisis"
    return out


def crisis_spread_multiplier(risk_off_score: pd.Series) -> pd.Series:
    """A priori spread multiplier series (1x / 3x / 10x) from ``macro_risk_off_score``."""
    tiers = crisis_spread_tier(risk_off_score)
    return tiers.map(CRISIS_SPREAD_MULTIPLIERS).astype(float)


def stressed_one_way_bps(scenario: CostScenario, multiplier: float) -> float:
    """One-way all-in bps with only ``spread_bps`` scaled by ``multiplier``."""
    return float(scenario.fee_bps + scenario.spread_bps * multiplier + scenario.impact_bps)


def apply_crisis_costs(
    gross_returns: pd.Series,
    turnover_one_way: pd.Series,
    base: CostScenario,
    multipliers: pd.Series,
) -> pd.Series:
    """Net returns = gross - traded_notional x stressed one-way cost.

    ``turnover_one_way`` is the standard one-sided turnover (0.5·Σ|Δw|); cost is charged on
    both legs (``2 · turnover_one_way · one_way_bps / 1e4``), matching :func:`cost_drag`.
    """
    g = gross_returns.astype(float)
    to = turnover_one_way.reindex(g.index).fillna(0.0).astype(float)
    mult = multipliers.reindex(g.index).fillna(CRISIS_SPREAD_MULTIPLIERS["calm"]).astype(float)
    one_way = base.fee_bps + base.spread_bps * mult + base.impact_bps
    cost = 2.0 * to * (one_way / 1e4)
    return g - cost


@dataclass(frozen=True)
class CrisisCostStressReport:
    """One-page crisis-cost stress for a promoted book — advisory only."""

    book: str
    market: str
    scenario: str
    scenarios: pd.DataFrame  # rows base/state_linked/static_*; cols sharpe/total_return/...
    tier_days: pd.Series  # calm/alert/crisis day counts under the linked path
    survives_crisis: bool  # informational: state_linked Sharpe > 0
    is_kill_gate: bool = False  # always False — never wired into promote


def crisis_cost_stress_report(
    weights: pd.DataFrame,
    asset_returns: pd.DataFrame,
    risk_off_score: pd.Series,
    *,
    market: str,
    scenario: str = "central",
    book: str = "",
    periods_per_year: int = 252,
) -> CrisisCostStressReport:
    """Reprice a weight book under base / state-linked / static alert / static crisis spreads.

    Parameters
    ----------
    weights:
        ``(dates x names)`` target weights (promoted book).
    asset_returns:
        Matching asset return panel (same columns).
    risk_off_score:
        Causal :func:`~quant.macro.indicators.macro_risk_off_score` aligned to ``weights.index``.
    market / scenario:
        Look up the measured :func:`~quant.core.cost_model.cost_profile` triple; only its
        ``spread_bps`` is multiplied under stress.
    """
    from quant.backtest.metrics import compute_metrics
    from quant.model.ensemble import signal_returns

    w = weights.sort_index()
    rets = asset_returns.reindex(index=w.index, columns=w.columns)
    score = risk_off_score.reindex(w.index)
    gross = signal_returns({"b": w}, rets)["b"]
    dw = w.fillna(0.0).diff().abs().sum(axis=1)
    turnover = (0.5 * dw).fillna(0.0)

    base = cost_profile(market).scenario(scenario)
    linked_mult = crisis_spread_multiplier(score).fillna(CRISIS_SPREAD_MULTIPLIERS["calm"])
    mult_paths: dict[str, pd.Series] = {
        "base": pd.Series(CRISIS_SPREAD_MULTIPLIERS["calm"], index=w.index),
        "state_linked": linked_mult,
        "static_alert": pd.Series(CRISIS_SPREAD_MULTIPLIERS["alert"], index=w.index),
        "static_crisis": pd.Series(CRISIS_SPREAD_MULTIPLIERS["crisis"], index=w.index),
    }

    rows: dict[str, dict[str, float]] = {}
    for name in _SCENARIO_ROWS:
        net = apply_crisis_costs(gross, turnover, base, mult_paths[name])
        rows[name] = {
            **_metrics(net, periods_per_year=periods_per_year, compute_metrics=compute_metrics),
            "mean_spread_mult": float(mult_paths[name].mean()),
        }
    scenarios = pd.DataFrame.from_dict(rows, orient="index").reindex(
        index=list(_SCENARIO_ROWS), columns=list(_METRIC_COLS)
    )

    tiers = crisis_spread_tier(score)
    tier_days = (
        tiers.dropna().value_counts().reindex(["calm", "alert", "crisis"], fill_value=0).astype(int)
    )
    missing = int(len(w) - int(tier_days.sum()))
    if missing:
        tier_days = tier_days.copy()
        tier_days.loc["calm"] = int(tier_days.loc["calm"]) + missing

    survives = bool(scenarios.loc["state_linked", "sharpe"] > 0.0)
    return CrisisCostStressReport(
        book=book,
        market=market,
        scenario=scenario,
        scenarios=scenarios,
        tier_days=tier_days,
        survives_crisis=survives,
        is_kill_gate=False,
    )


def _metrics(
    returns: pd.Series,
    *,
    periods_per_year: int,
    compute_metrics: Any,
) -> dict[str, float]:
    """Compound daily returns into equity metrics (same convention as regime._window_metrics)."""
    clean = returns.dropna()
    if clean.empty:
        return {"sharpe": float("nan"), "total_return": float("nan"), "max_drawdown": float("nan")}
    equity = np.concatenate([[1.0], (1.0 + clean.to_numpy()).cumprod()])
    m = compute_metrics(pd.Series(equity), periods_per_year=periods_per_year)
    return {
        "sharpe": float(m.sharpe),
        "total_return": float(m.total_return),
        "max_drawdown": float(m.max_drawdown),
    }
