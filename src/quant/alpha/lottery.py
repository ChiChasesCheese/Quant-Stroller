"""Lottery-preference factors.

Bali, Cakici, Whitelaw (2011, JFE) document that stocks whose maximum single-day
return over the past month is high tend to *underperform* subsequently — investors
who love lottery-like upside overpay for right-tail. The construct is one number
per stock per day (the trailing-window max of daily returns), and is deliberately
distinct from betting-against-beta / low-vol / residual-momentum:

  * BAB uses market beta.
  * Low-vol uses the full standard deviation of returns.
  * MAX uses only the extreme right-tail realization.

Cousins (both here for research completeness, priced by the same lottery-aversion
mechanism but statistically different): realized skewness of daily returns.
Positive skew = lottery-like return distribution → overpricing → low future
returns.

Both are strictly causal: rolling with a positive window and pct_change with a
positive window read only bar t and earlier bars.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class MaxLottery(Factor):
    """MAX_i,t = max of daily returns over the past ``window`` bars.

    High values indicate lottery-like upside realizations — Bali-Cakici-Whitelaw
    predict subsequent underperformance. Rank low-to-high and long the bottom.
    """

    def __init__(self, window: int = 21) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        self.name = f"max_lottery_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        ret = bars["close"].astype(float).pct_change(fill_method=None)
        return ret.rolling(self.window).max()


class RealizedSkewness(Factor):
    """Rolling sample skewness of daily returns over ``window`` bars.

    High positive skew = lottery-like distribution. Same trade direction as MAX:
    rank low-to-high, long the low-skew names.
    """

    def __init__(self, window: int = 63) -> None:
        if window < 3:
            raise ValueError(f"window must be >= 3, got {window}")
        self.window = int(window)
        self.name = f"realized_skew_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        ret = bars["close"].astype(float).pct_change(fill_method=None)
        return ret.rolling(self.window).skew()


def max_lottery_score(close: pd.DataFrame, *, window: int = 21) -> pd.DataFrame:
    """Wide-panel MAX score: per-column trailing max of daily returns.

    Vectorized over the whole panel so a downstream ``panel_signal`` can rank
    it cross-sectionally each month. Returns NaN in cells where the source
    ``close`` has NaN or the trailing window is under-populated.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    ret = close.astype(float).pct_change(fill_method=None)
    return ret.rolling(window).max()


def realized_skew_score(close: pd.DataFrame, *, window: int = 63) -> pd.DataFrame:
    """Wide-panel realized-skewness score: per-column rolling skew of daily returns."""
    if window < 3:
        raise ValueError(f"window must be >= 3, got {window}")
    ret = close.astype(float).pct_change(fill_method=None)
    return ret.rolling(window).skew()


def _rolling_max_row_causal(close: pd.DataFrame, window: int) -> pd.DataFrame:
    """Diagnostic reference: computes the same score with a Python-level loop.

    Used only in tests to cross-check the vectorized rolling.max path against
    a naive implementation. Not exported.
    """
    ret = close.astype(float).pct_change(fill_method=None)
    out = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    for i in range(window - 1, len(close)):
        block = ret.iloc[i - window + 1 : i + 1]
        out.iloc[i] = block.max(axis=0, skipna=False)
    return out
