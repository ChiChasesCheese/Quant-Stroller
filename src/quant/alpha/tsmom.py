"""Time-series momentum factors.

The canonical time-series momentum signal is the sign of the trailing
``lookback - skip`` cumulative return:

    R_t = close[t - skip] / close[t - lookback] - 1
    sign_t = +1 if R_t > 0 else -1   (or 0)

This is the signal used in Moskowitz, Ooi & Pedersen (2012),
"Time Series Momentum" (JFE 104, 228-250) and is distinct from
cross-sectional momentum (which ranks assets against each other)
and from event-driven trend breakouts (Donchian / Turtle).

We export two factors:

  - ``TSMomSignal``: the raw cumulative return over a 12-1 window
    (default ``lookback=252, skip=21``). The sign of this is the
    TSMOM position direction.
  - ``RealizedVol``: annualized realized volatility from log returns
    over a rolling window. Used by the TSMOM strategy to scale
    position size inversely to recent risk.

Causality
---------
Both factors are strictly backward-looking and use ``pct_change``,
``shift``, and ``rolling`` operators only on past data. The first
``lookback`` (or ``window``) observations are NaN. Consumers must
treat NaNs as "no signal yet".
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class TSMomSignal(Factor):
    """Trailing cumulative return over a ``lookback - skip`` window.

    Returns ``close[t - skip] / close[t - lookback] - 1`` at each bar.
    Taking the sign of this series gives the canonical Moskowitz-Ooi-
    Pedersen 12-1 TSMOM signal (default values 252 trading days, skip 21).

    The ``skip`` is the standard Jegadeesh-Titman convention: the most
    recent month is excluded because short-horizon return is dominated
    by reversal rather than trend.
    """

    def __init__(self, lookback: int = 252, skip: int = 21) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if skip < 0:
            raise ValueError(f"skip must be >= 0, got {skip}")
        if skip >= lookback:
            raise ValueError(f"skip ({skip}) must be < lookback ({lookback})")
        self.lookback = int(lookback)
        self.skip = int(skip)
        self.name = f"tsmom_{lookback}_{skip}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        # Past return between t-lookback and t-skip. shift() is causal.
        past = close.shift(self.lookback)
        recent = close.shift(self.skip) if self.skip > 0 else close
        return recent / past - 1.0


class RealizedVol(Factor):
    """Annualized realized volatility of log returns over a rolling window.

    Uses log returns (``log(close_t / close_{t-1})``) which are additive and
    closer to normal than simple returns over short windows. Annualized by
    ``sqrt(periods_per_year)``.

    Strictly causal: the value at bar t is computed from returns up to and
    including bar t. Consumers that need a strictly *prior* estimate must
    apply ``shift(1)`` themselves.
    """

    def __init__(self, window: int = 60, periods_per_year: int = 252) -> None:
        if window < 5:
            raise ValueError(f"window must be >= 5, got {window}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.window = int(window)
        self.periods_per_year = int(periods_per_year)
        self.name = f"rvol_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        logret = np.log(close / close.shift(1))
        return logret.rolling(self.window).std() * np.sqrt(self.periods_per_year)
