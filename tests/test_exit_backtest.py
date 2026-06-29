"""Backtest wiring for exit-managed trades + thin per-symbol multi-asset runner."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.backtest.exit_backtest import backtest_with_exits, run_universe
from quant.strategy.exits import ExitPolicy


def _bars(closes: list[float], start: str = "2024-06-25 13:30") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(closes), freq="5min", tz="UTC")
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c})


def _sig(index: pd.DatetimeIndex, at: list[int]) -> pd.Series:
    s = pd.Series(False, index=index)
    if at:
        s.iloc[at] = True
    return s


def test_backtest_one_winning_trade() -> None:
    # entry signal t0 -> enter open[t1]=100; exit signal t3 -> close[t3]=110 -> +10%
    bars = _bars([100, 100, 105, 110, 110, 110])
    res = backtest_with_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, [3]),
        bars,
        ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0),
        cost_bps=0.0,
        bar_minutes=5,
    )
    assert res.stats["n_trades"] == 1
    assert res.stats["win_rate"] == 1.0
    assert res.stats["total_return"] == pytest.approx(0.10)


def test_cost_reduces_return() -> None:
    bars = _bars([100, 100, 105, 110, 110, 110])
    free = backtest_with_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, [3]),
        bars,
        ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0),
        cost_bps=0.0,
        bar_minutes=5,
    )
    costed = backtest_with_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, [3]),
        bars,
        ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0),
        cost_bps=50.0,
        bar_minutes=5,
    )
    assert costed.stats["total_return"] < free.stats["total_return"]


def test_stats_have_drawdown_and_profit_factor() -> None:
    bars = _bars([100, 100, 105, 110, 110, 110])
    res = backtest_with_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, [3]),
        bars,
        ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0),
        cost_bps=0.0,
        bar_minutes=5,
    )
    for k in ("n_trades", "win_rate", "total_return", "avg_ret", "profit_factor", "max_drawdown"):
        assert k in res.stats


def test_run_universe_aggregates_per_symbol() -> None:
    # two symbols, each one +10% trade -> aggregate total ~ +10% (equal capital)
    b1 = _bars([100, 100, 105, 110, 110, 110])
    b2 = _bars([50, 50, 52, 55, 55, 55])  # 50 -> 55 = +10%
    panels = {
        "AAA": {"entries": _sig(b1.index, [0]), "exits": _sig(b1.index, [3]), "bars": b1},
        "BBB": {"entries": _sig(b2.index, [0]), "exits": _sig(b2.index, [3]), "bars": b2},
    }
    agg = run_universe(
        panels, ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0), cost_bps=0.0, bar_minutes=5
    )
    assert agg.stats["n_trades"] == 2
    assert agg.stats["total_return"] == pytest.approx(0.10, abs=1e-6)


def test_no_trades_is_flat() -> None:
    bars = _bars([100, 100, 100, 100, 100, 100])
    res = backtest_with_exits(
        _sig(bars.index, []), _sig(bars.index, []), bars, ExitPolicy(), cost_bps=10.0, bar_minutes=5
    )
    assert res.stats["n_trades"] == 0
    assert res.stats["total_return"] == 0.0
