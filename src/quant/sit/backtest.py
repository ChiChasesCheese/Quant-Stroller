"""The paper's evaluation protocol, ported from the official ``exp_main.eval``.

Protocol: collect one weight vector per test date (first-occurrence rule over the
sequential test samples), hold weights between rebalance dates (~every 20 trading
days), charge ``turnover x cost_bps`` on rebalance days only, compound capital on
next-day close-to-close returns, and report the official metrics table
(Sharpe / Sortino / MaxDrawdown / AnnualReturn / AnnualVol / FinalWealthFactor /
WinRate, all on 252 days).

Pure numpy/pandas — usable without the ``ml`` extra. ``daily_weights`` exposes the
held (post-rebalance-schedule) weights as a ``date x asset`` frame so the same
track can be pushed through ``quant.experiment.run_experiment``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from quant.sit.dataset import SitSamples


def collect_weight_table(samples: SitSamples, weights: NDArray[np.float32]) -> pd.DataFrame:
    """One weight row per prediction date — official first-occurrence rule.

    The official eval iterates test samples in order and keeps the *first* weight
    seen for each date (i.e. from the earliest sample whose horizon covers it).
    ``weights`` is ``predict_weights`` output, ``(n, horizon, n_assets)``.
    """
    if weights.shape[:2] != samples.pred_dates.shape:
        raise ValueError("weights do not match samples")
    rows: dict[pd.Timestamp, NDArray[np.float32]] = {}
    for i in range(samples.n_samples):
        for t in range(samples.horizon):
            date = pd.Timestamp(samples.pred_dates[i, t])
            if date not in rows:
                rows[date] = weights[i, t]
    frame = pd.DataFrame.from_dict(rows, orient="index", columns=samples.assets)
    return frame.sort_index()


def collect_return_table(samples: SitSamples) -> pd.DataFrame:
    """Realised next-day returns per prediction date (same first-occurrence rule)."""
    rows: dict[pd.Timestamp, NDArray[np.float32]] = {}
    for i in range(samples.n_samples):
        for t in range(samples.horizon):
            date = pd.Timestamp(samples.pred_dates[i, t])
            if date not in rows:
                rows[date] = samples.fut_ret[i, t]
    frame = pd.DataFrame.from_dict(rows, orient="index", columns=samples.assets)
    return frame.sort_index()


def rebalance_schedule(dates: pd.DatetimeIndex, step: int = 20) -> pd.DatetimeIndex:
    """Every ``step``-th trading day starting from the first — the official cadence.

    The official code hard-codes 63 dates for 2020-2024; on its own test dates this
    generator reproduces the same ~monthly cadence (offset by the release's one-day
    start quirk, which the equity loop neutralises: the first date always rebalances
    because no weights are held yet).
    """
    return dates[::step]


@dataclass(frozen=True)
class BacktestResult:
    equity: pd.Series  # capital after each day
    daily_returns: pd.Series
    daily_weights: pd.DataFrame  # weights actually held on each day
    metrics: dict[str, float]


def official_metrics(equity: NDArray[np.float64], rets: NDArray[np.float64]) -> dict[str, float]:
    ann = 252
    sharpe = rets.mean() / (rets.std() + 1e-12) * math.sqrt(ann)
    with np.errstate(invalid="ignore"):  # no losing days -> NaN Sortino, as in the release
        neg_std = rets[rets < 0].std() + 1e-12
    sortino = rets.mean() / neg_std * math.sqrt(ann)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / (peak + 1e-12)))
    final_wf = float(equity[-1] / equity[0])
    return {
        "Sharpe": float(sharpe),
        "Sortino": float(sortino),
        "MaxDrawdown": max_dd,
        "AnnualReturn": float(final_wf ** (ann / len(rets)) - 1.0),
        "AnnualVol": float(rets.std() * math.sqrt(ann)),
        "FinalWealthFactor": final_wf,
        "WinRate": float((rets > 0).mean()),
    }


def run_paper_backtest(
    pred_weights: pd.DataFrame,
    realised_returns: pd.DataFrame,
    *,
    rebalance_dates: pd.DatetimeIndex | None = None,
    cost_bps: float = 0.0,
    initial_capital: float = 10_000.0,
) -> BacktestResult:
    """Hold-between-rebalances equity loop, official cost and metric conventions."""
    if not pred_weights.index.equals(realised_returns.index):
        raise ValueError("weight and return tables must share the same dates")
    dates = pd.DatetimeIndex(pred_weights.index)
    rebal = set(rebalance_dates if rebalance_dates is not None else rebalance_schedule(dates))

    cost_rate = cost_bps * 1e-4
    capital = initial_capital
    prev_w = np.zeros(pred_weights.shape[1])
    current_w: NDArray[np.float64] | None = None

    equity = [capital]
    daily_rets: list[float] = []
    held_rows: list[NDArray[np.float64]] = []

    for date in dates:
        cost = 0.0
        if current_w is None or date in rebal:
            current_w = pred_weights.loc[date].to_numpy(dtype=np.float64)
            turnover = float(np.abs(current_w - prev_w).sum())
            cost = turnover * cost_rate * capital
            prev_w = current_w.copy()
        prev_cap = capital
        pnl = float(current_w @ realised_returns.loc[date].to_numpy(dtype=np.float64)) * prev_cap
        pnl -= cost
        capital += pnl
        equity.append(capital)
        daily_rets.append(pnl / (prev_cap + 1e-12))
        held_rows.append(current_w)

    eq = np.asarray(equity)
    rets = np.asarray(daily_rets)
    return BacktestResult(
        equity=pd.Series(eq[1:], index=dates, name="equity"),
        daily_returns=pd.Series(rets, index=dates, name="ret"),
        daily_weights=pd.DataFrame(held_rows, index=dates, columns=pred_weights.columns),
        metrics=official_metrics(eq, rets),
    )
