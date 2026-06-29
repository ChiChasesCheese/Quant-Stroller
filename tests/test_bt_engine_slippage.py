"""BTEngine slippage_perc wires backtrader set_slippage_perc (event-driven cross-check)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.bt_engine import BTEngine
from quant.strategy.sma_crossover import SmaCrossover


def _choppy_bars(n: int = 250) -> pd.DataFrame:
    # choppy series -> the SMA crossover trades often, so slippage on fills bites
    rng = np.random.default_rng(3)
    idx = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    close = 100 * (1 + np.cumsum(rng.normal(0, 0.01, n)))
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


def test_slippage_reduces_net_return() -> None:
    bars = _choppy_bars()
    strat = SmaCrossover(fast=5, slow=20)
    no_slip = BTEngine(init_cash=100_000, commission_bps=0.0, slippage_perc=0.0).run(bars, strat)
    with_slip = BTEngine(init_cash=100_000, commission_bps=0.0, slippage_perc=0.01).run(bars, strat)
    # 1% per-fill slippage must cost something across many trades
    assert with_slip.equity.iloc[-1] < no_slip.equity.iloc[-1]


def test_zero_slippage_is_default_unchanged() -> None:
    bars = _choppy_bars()
    strat = SmaCrossover(fast=5, slow=20)
    a = BTEngine(init_cash=100_000, commission_bps=0.0).run(bars, strat)
    b = BTEngine(init_cash=100_000, commission_bps=0.0, slippage_perc=0.0).run(bars, strat)
    assert a.equity.iloc[-1] == b.equity.iloc[-1]
