"""Spread / cross-sectional factors used by stat-arb strategies.

These factors take a single-asset bars DataFrame and return a scalar series.
The pairs-trading strategy uses ``RollingZScore`` on a pre-computed
log-spread to drive its entry/exit logic, but the factor itself is generic
and can be applied to any close-like series the caller chooses to put in
``bars["close"]`` (price, log-price, residual, ratio, ...).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class RollingZScore(Factor):
    """Standardized score of bars["close"] against its rolling mean / stdev.

    For window ``w``, computes::

        z_t = (close_t - mean(close_{t-w+1 .. t})) / std(close_{t-w+1 .. t})

    No causal shift is applied inside the factor itself — the strategy /
    engine consuming this output is responsible for the one-bar execution
    lag (this matches the rest of the alpha library).

    Returns NaN where the rolling stdev is exactly zero (degenerate flat
    window). Use ``min_periods=window`` semantics — leading NaN equal to
    the window size.
    """

    def __init__(self, window: int = 60) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        self.name = f"zscore_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        x = bars["close"].astype(float)
        ma = x.rolling(self.window).mean()
        sd = x.rolling(self.window).std(ddof=0)
        sd_nz = sd.where(sd > 0, other=np.nan)
        return (x - ma) / sd_nz
