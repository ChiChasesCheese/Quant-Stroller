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


class TSMomSignal(Factor):
    """Time-series momentum signal: sign of past ``lookback``-bar total return.

    Moskowitz-Ooi-Pedersen (2012) "Time Series Momentum" (JFE 104, 228-250)
    establish that the sign of the past 12-month return is a robust positive
    predictor of the next 1-month return across 58 instruments spanning four
    asset classes (equity indices, fixed-income futures, FX, commodities).
    The signal is *per-asset* (each instrument vs. its own history), which
    distinguishes it from cross-sectional momentum where ranking happens
    across the asset universe.

    Output convention:

      - ``+1``  past-window return strictly > 0
      - ``-1``  past-window return strictly < 0
      - ``0``  past-window return exactly 0
      - ``NaN`` insufficient history (first ``lookback`` bars)

    Strictly causal: at bar t uses ``close[t]`` and ``close[t - lookback]``.
    The portfolio engine adds an additional ``shift(1)`` at execution.
    """

    def __init__(self, lookback: int = 252) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        self.lookback = int(lookback)
        self.name = f"tsmom_sign_{lookback}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        ret = bars["close"].astype(float).pct_change(self.lookback)
        # ``np.sign`` is element-wise and preserves NaN. Cast back to a pandas
        # Series with the original (range) index to match Factor contract.
        sig = pd.Series(np.sign(ret.to_numpy()), index=ret.index, dtype=float)
        return sig


class BBPercentB(Factor):
    """Bollinger %B = (close - lower_band) / (upper_band - lower_band).

    Maps price location within a Bollinger band to ``[0, 1]`` (technically
    unbounded if price escapes the bands). The classic discretionary read:

      - %B ≤ 0  : close at/below lower band → oversold candidate.
      - %B ≥ 1  : close at/above upper band → overbought.
      - %B = 0.5: close exactly on the moving-average centre line.

    All inputs are strictly backward-looking (rolling mean/std up to bar t),
    so the series is causal — the engine adds one more shift at execution.
    """

    def __init__(self, window: int = 20, num_std: float = 2.0) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if num_std <= 0:
            raise ValueError(f"num_std must be > 0, got {num_std}")
        self.window = int(window)
        self.num_std = float(num_std)
        self.name = f"bb_pctb_{window}_{num_std:g}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        ma = close.rolling(self.window).mean()
        sd = close.rolling(self.window).std(ddof=0)
        lower = ma - self.num_std * sd
        upper = ma + self.num_std * sd
        width = (upper - lower).replace(0, np.nan)
        return (close - lower) / width
