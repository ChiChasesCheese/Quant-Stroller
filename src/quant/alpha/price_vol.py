"""Classic price/volume factors."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class Momentum(Factor):
    """Simple N-period total return."""

    def __init__(self, window: int = 20) -> None:
        self.window = window
        self.name = f"momentum_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return bars["close"].pct_change(self.window)


class Reversal(Factor):
    """Negative of short-horizon return (1-day mean reversion signal)."""

    def __init__(self, window: int = 5) -> None:
        self.window = window
        self.name = f"reversal_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return -bars["close"].pct_change(self.window)


class Volatility(Factor):
    """Rolling annualized volatility of log returns."""

    def __init__(self, window: int = 20, periods_per_year: int = 252) -> None:
        self.window = window
        self.periods_per_year = periods_per_year
        self.name = f"vol_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        logret = np.log(bars["close"] / bars["close"].shift(1))
        return logret.rolling(self.window).std() * np.sqrt(self.periods_per_year)
