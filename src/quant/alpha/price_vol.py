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


class VIXSpikeZ(Factor):
    """Rolling z-score of an external implied-vol series (typically VIX).

    Quantifies how "panicked" the market is relative to its own recent
    history. A z-score > 1.5 corresponds to a roughly 7%-tail-probability
    spike under a normal approximation; in practice the realised tail is
    fatter, so this threshold catches genuine fear regimes (March 2020,
    Sept 2022, Aug 2024).

    The factor takes the VIX (or any equivalent IV gauge) at construction
    time and ignores ``bars`` except for index alignment, so it composes
    with single-asset Strategy code that does not otherwise know about
    options markets. The implementation is strictly causal: the z-score
    at bar t is computed from VIX values up to t-1, then shifted one more
    bar (the engine's standard "decided at t-1, traded at t" assumption).
    """

    def __init__(self, vix: pd.Series, window: int = 20) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if not isinstance(vix, pd.Series):
            raise TypeError(f"vix must be a pd.Series, got {type(vix).__name__}")
        if vix.empty:
            raise ValueError("vix series is empty")
        if not isinstance(vix.index, pd.DatetimeIndex):
            raise TypeError("vix index must be a DatetimeIndex")
        if vix.index.tz is None:
            raise ValueError("vix index must be tz-aware (UTC)")
        self.vix = vix.sort_index().astype(float)
        self.window = int(window)
        self.name = f"vix_spike_z_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        ts = pd.to_datetime(bars["ts"], utc=True)
        aligned = (
            self.vix.reindex(self.vix.index.union(ts))
            .sort_index()
            .ffill()
            .reindex(ts)
            .reset_index(drop=True)
        )
        ma = aligned.rolling(self.window).mean()
        sd = aligned.rolling(self.window).std(ddof=0)
        z = ((aligned - ma) / sd.replace(0.0, np.nan)).shift(1)
        return z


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
