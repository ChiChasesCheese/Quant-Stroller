"""Classic SMA crossover: long when fast SMA > slow SMA."""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class SmaCrossover(Strategy):
    def __init__(self, fast: int = 20, slow: int = 50) -> None:
        if fast >= slow:
            raise ValueError(f"fast ({fast}) must be < slow ({slow})")
        self.fast = fast
        self.slow = slow
        self.name = f"sma_{fast}_{slow}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"]
        fast_ma = close.rolling(self.fast).mean()
        slow_ma = close.rolling(self.slow).mean()
        above = fast_ma > slow_ma
        cross_up = above & ~above.shift(1, fill_value=False)
        cross_down = ~above & above.shift(1, fill_value=False)
        return Signal(long_entries=cross_up.fillna(False), long_exits=cross_down.fillna(False))
