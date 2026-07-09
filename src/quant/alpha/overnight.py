"""Overnight-return factors.

Economic thesis (Kelly-Clark 2008, Lou-Polk-Skouras 2015, Bogousslavsky 2020):
each daily bar splits into two disjoint sessions ---

    overnight  = open_t / close_{t-1} - 1     (close -> next open)
    intraday   = close_t / open_t   - 1       (open  -> close)

The empirical decomposition is stark and robust across decades of US equity
data: virtually the entire equity risk premium accrues *overnight*, while the
intraday session is flat-to-negative. Two of the leading explanations --
tug-of-war between overnight-driven institutional flow (news, close-price
rebalance) and intraday liquidity/noise traders (Lou 2015); and clientele
persistence in the same-name overnight component (Bogousslavsky 2020) --
imply that overnight returns should also *persist* in the cross-section, i.e.
past overnight winners are more likely to have positive overnight returns
tomorrow.

The two factors below are the primitives we build the strategy from:

  - ``OvernightMomentum(window)``:   rolling sum of overnight returns.
    Higher = "sunny side up" persistence signal for continuing to hold
    overnight. Uses open + close; needs an OHLC bar frame.
  - ``IntradayReturn(window)``:      rolling sum of intraday returns.
    Included as the anomaly's mechanical mirror (used in the report and
    the anomaly-invariance test), not typically as a trading signal.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def _overnight_series(bars: pd.DataFrame) -> pd.Series:
    """Overnight return: (open_t / close_{t-1}) - 1, aligned to ``bars.index``.

    The first row is NaN (no prior close). ``inf`` from a zero prior close
    is coerced to NaN so downstream rolling ops don't propagate ``inf`` into
    every window. Strictly causal: uses only close at t-1 and open at t.
    """
    open_ = bars["open"].astype(float)
    close = bars["close"].astype(float)
    r = open_ / close.shift(1) - 1.0
    return r.replace([np.inf, -np.inf], np.nan)


def _intraday_series(bars: pd.DataFrame) -> pd.Series:
    """Intraday return: (close_t / open_t) - 1."""
    open_ = bars["open"].astype(float)
    close = bars["close"].astype(float)
    r = close / open_ - 1.0
    return r.replace([np.inf, -np.inf], np.nan)


class OvernightMomentum(Factor):
    """Trailing sum of overnight returns over ``window`` days.

    Positive value = the name has been earning positive overnight returns
    on balance; the Lou et al. (2015) persistence result says this is
    likely to continue tomorrow overnight. Realised close-to-close by the
    normal harness is a lower bound (any signal decay over the intraday
    session is left in as a drag).
    """

    def __init__(self, window: int = 20) -> None:
        if window < 1:
            raise ValueError(f"window must be >= 1, got {window}")
        self.window = int(window)
        self.name = f"overnight_mom_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return _overnight_series(bars).rolling(self.window, min_periods=self.window).sum()


class IntradayReturn(Factor):
    """Trailing sum of intraday (open->close) returns over ``window`` days.

    Included for the anomaly *decomposition* (in the research script we
    show ``E[overnight] >> E[intraday]`` for major US index ETFs). Not
    a trading signal on its own -- if the anomaly persists then a raw
    intraday-momentum signal is expected to be flat or slightly negative
    on average.
    """

    def __init__(self, window: int = 20) -> None:
        if window < 1:
            raise ValueError(f"window must be >= 1, got {window}")
        self.window = int(window)
        self.name = f"intraday_ret_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return _intraday_series(bars).rolling(self.window, min_periods=self.window).sum()


__all__ = ["IntradayReturn", "OvernightMomentum"]
