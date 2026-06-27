"""Common risk-adjusted metrics computed from an equity curve."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass
class BacktestResult:
    equity: pd.Series  # cumulative equity curve
    returns: pd.Series  # per-bar returns
    trades: pd.DataFrame | None = None
    total_return: float = 0.0
    cagr: float = 0.0
    sharpe: float = 0.0
    sortino: float = 0.0
    max_drawdown: float = 0.0
    calmar: float = 0.0
    max_drawdown_duration: int = 0
    best_day: float = 0.0
    worst_day: float = 0.0
    avg_daily_return: float = 0.0
    win_day_pct: float = 0.0

    def summary(self) -> dict[str, float]:
        return {
            k: v
            for k, v in asdict(self).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }


def compute_metrics(equity: pd.Series, periods_per_year: int = 252) -> BacktestResult:
    equity = equity.dropna()
    if equity.empty:
        return BacktestResult(equity=equity, returns=pd.Series(dtype=float))

    returns = equity.pct_change().dropna()
    total_return = float(equity.iloc[-1] / equity.iloc[0] - 1.0)
    years = max(len(equity) / periods_per_year, 1e-9)
    cagr = float((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1.0)

    if returns.std() > 0:
        sharpe = float(returns.mean() / returns.std() * np.sqrt(periods_per_year))
    else:
        sharpe = 0.0

    downside = returns[returns < 0]
    if len(downside) > 0 and downside.std() > 0:
        sortino = float(returns.mean() / downside.std() * np.sqrt(periods_per_year))
    else:
        sortino = 0.0

    peak = equity.cummax()
    dd = (equity / peak) - 1.0
    max_dd = float(dd.min())
    calmar = float(cagr / abs(max_dd)) if max_dd < 0 else 0.0

    # Equity-curve metrics (no trade list needed — pure geometry on the curve).
    max_dd_duration = _max_underwater_bars(equity)
    if len(returns) > 0:
        best_day = float(returns.max())
        worst_day = float(returns.min())
        avg_daily_return = float(returns.mean())
        win_day_pct = float((returns > 0).mean())
    else:
        best_day = worst_day = avg_daily_return = win_day_pct = 0.0

    return BacktestResult(
        equity=equity,
        returns=returns,
        total_return=total_return,
        cagr=cagr,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=max_dd,
        calmar=calmar,
        max_drawdown_duration=max_dd_duration,
        best_day=best_day,
        worst_day=worst_day,
        avg_daily_return=avg_daily_return,
        win_day_pct=win_day_pct,
    )


def _max_underwater_bars(equity: pd.Series) -> int:
    """Longest run of consecutive bars spent strictly below a prior peak.

    A bar is "underwater" when equity is below the running maximum. The metric
    is the length (in bars) of the longest such run; a trailing run that never
    recovers by the end of the series counts as a truncated lower bound.
    """
    underwater = equity < equity.cummax()
    longest = 0
    current = 0
    for flag in underwater.to_numpy():
        if flag:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return int(longest)
