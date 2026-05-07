"""Pair-formation factors for statistical-arbitrage strategies.

The classical Engle-Granger cointegration framework identifies a hedge
ratio ``β`` such that the residual ``log P_A - β · log P_B`` is stationary.
Outside academic settings the relationship is rarely stable across
decades — funding regimes, refinery capacity, global flows shift it. So
we estimate ``β`` on a *rolling* window and re-fit at every bar, using
only data through ``t-1`` so the spread at bar ``t`` does not peek.

This module exposes one factor — :class:`RollingHedgeRatio` — that
returns the time series of ``β_t``. Spread construction itself
(``log P_A,t - β_{t-1} · log P_B,t``) is a one-liner the caller writes
in their research script; keeping it out of the factor lets the same
``β`` series feed Kalman / OLS / ridge variants without API churn.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class RollingHedgeRatio(Factor):
    """Rolling OLS slope ``β_t`` of log ``y`` on log ``x`` over a fixed window.

    Output series at index ``t`` is the slope fitted on
    ``[t - window + 1, t]`` log-prices, *inclusive of t*. The strategy
    layer is responsible for shifting by one bar (``β_{t-1}``) before
    using it to construct the spread at bar ``t`` — the same shift
    discipline applied to Bollinger bands in ``bb_reversion.py``.

    The factor's input bars frame must contain two extra columns —
    ``y`` and ``x`` — beyond the standard OHLCV. The strategy /
    research layer attaches them (typically ``y = log P_A``,
    ``x = log P_B``).
    """

    def __init__(self, window: int = 60, min_periods: int | None = None) -> None:
        if window < 5:
            raise ValueError(f"window must be >= 5, got {window}")
        if min_periods is not None and min_periods < 2:
            raise ValueError(f"min_periods must be >= 2, got {min_periods}")
        self.window = int(window)
        self.min_periods = int(min_periods) if min_periods is not None else self.window
        self.name = f"rhedge_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "y" not in bars.columns or "x" not in bars.columns:
            raise KeyError("RollingHedgeRatio expects 'y' and 'x' columns on bars")
        y = bars["y"].astype(float)
        x = bars["x"].astype(float)
        # Vectorized rolling OLS slope:
        #   β = ( E[xy] - E[x] E[y] ) / ( E[x²] - E[x]² )
        # Using pandas rolling with `min_periods` to gracefully handle
        # short prefixes / leading NaNs.
        w, mp = self.window, self.min_periods
        mean_x = x.rolling(w, min_periods=mp).mean()
        mean_y = y.rolling(w, min_periods=mp).mean()
        mean_xy = (x * y).rolling(w, min_periods=mp).mean()
        mean_xx = (x * x).rolling(w, min_periods=mp).mean()
        var_x = mean_xx - mean_x * mean_x
        cov_xy = mean_xy - mean_x * mean_y
        beta = cov_xy / var_x.replace(0, np.nan)
        return beta
