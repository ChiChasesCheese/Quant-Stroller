"""Book turnover and its cost drag — the cost side of the capacity / decay tradeoff.

A fast-decaying signal (see :func:`quant.alpha.decay.ic_decay_profile`) has to be re-traded
often, and turnover times the per-unit cost is the drag that eats the edge — the reason elite
shops prize signals whose returns scale with volatility rather than turnover. This module
quantifies that side of the tradeoff:

- :func:`cost_drag` — the annualized return drag from trading, computed on the actually-traded
  notional (both legs) at a per-unit cost. It equals ``2 · one-sided turnover · cost``, where
  one-sided turnover is ``0.5 · mean_t Σ_i |w_t,i - w_{t-1},i|`` (``1.0`` = the whole book
  replaced once per period) — the former ``portfolio_turnover`` helper (retired, qs-6yyk.10).
"""

from __future__ import annotations

import pandas as pd


def _traded_notional(weights: pd.DataFrame) -> pd.Series:
    """Per-period total absolute weight change ``Σ_i |w_t,i - w_{t-1},i|`` (both legs).

    NaNs are treated as flat (0) positions. The first row has no predecessor and is dropped."""
    w = weights.fillna(0.0)
    return w.diff().abs().sum(axis=1).iloc[1:]


def cost_drag(weights: pd.DataFrame, *, cost_bps: float, periods_per_year: int = 252) -> float:
    """Annualized return drag from trading the book at ``cost_bps`` per unit traded (one-way).

    ``mean_t(traded_notional_t) · cost_bps/1e4 · periods_per_year`` — the cost falls on the
    *actually traded* notional (both legs), so it equals ``2 · one-sided turnover · cost_bps/1e4
    · periods_per_year``. A static book has zero drag. This is the per-period turnover cost a
    fast signal pays; weigh it against the gross alpha its decay profile can capture."""
    traded = _traded_notional(weights)
    if traded.empty:
        return 0.0
    return float(traded.mean() * (cost_bps / 1e4) * periods_per_year)
