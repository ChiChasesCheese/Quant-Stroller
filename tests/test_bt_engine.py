"""Smoke-test the Backtrader engine on a synthetic trend."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.bt_engine import BTEngine
from quant.strategy.sma_crossover import SmaCrossover


def _trendy_bars(n: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    idx = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    noise = rng.normal(0, 0.005, n).cumsum()
    close = 100 * (1 + 0.0015 * np.arange(n) + noise)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1_000.0,
        }
    )


def test_bt_engine_produces_equity_curve() -> None:
    bars = _trendy_bars()
    strat = SmaCrossover(fast=10, slow=30)
    result = BTEngine(init_cash=100_000).run(bars, strat)
    assert len(result.equity) > 0
    # Equity should stay near cash-level because strategy either holds or not
    assert result.equity.iloc[0] > 0
    summary = result.summary()
    assert {"sharpe", "max_drawdown", "cagr", "total_return"}.issubset(summary.keys())
