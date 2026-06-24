"""Variance Risk Premium (VRP) factor.

The variance risk premium is the gap between option-implied variance and
the variance subsequently realized in the underlying. Empirically the
implied leg is systematically *too high* — option buyers overpay for
downside insurance — so the wedge is on average positive and is the
expected payoff to the variance-seller. A *positive* VRP also tends to
forecast positive forward equity returns at the 1-3 month horizon
(Bollerslev, Tauchen & Zhou 2009; Bollerslev, Marrone, Xu & Zhou 2014);
when the wedge collapses or turns negative, realized vol has caught up
with implied and forward equity returns are flat to negative.

This module computes the wedge causally so it can drive a next-day
exposure decision:

    VRP_t  =  IV_t^2   -   RV_t

where

    IV_t = VIX close at t, expressed as a *decimal* annualized vol
           (i.e. VIX/100 — VIX is quoted in percentage points).
    RV_t = annualized variance of trailing daily log returns of the
           underlying over the last ``rv_window`` bars.

Both legs use only information known at end-of-day t. The strategy that
consumes this factor must additionally lag by one bar before any
position is opened — `compute` does not double-shift.

Input contract
--------------
Unlike most factors in this repo, VRP requires *two* aligned price
series. To keep the Factor ABC (single ``bars`` argument) we expect the
caller to have merged the VIX close onto the underlying's bars as a
column called ``vix_close``. The standard ``ts/open/high/low/close/volume``
columns must still be present.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class VRPFactor(Factor):
    """Implied-minus-realized variance wedge, in annualized variance units.

    Args:
        rv_window: trailing window (bars) used for realized variance.
            21 ≈ one calendar month of trading days; 5 picks up the
            short-horizon component closer to the 1-month VIX horizon.
        periods_per_year: annualization factor for realized variance
            (252 for daily equity bars).
        vix_column: name of the column carrying the implied-vol level.
            Must be VIX-style: percentage points (so the factor divides
            by 100 internally to get a decimal annualized vol).
    """

    def __init__(
        self,
        rv_window: int = 21,
        periods_per_year: int = 252,
        vix_column: str = "vix_close",
    ) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")
        if not vix_column:
            raise ValueError("vix_column must be non-empty")
        self.rv_window = int(rv_window)
        self.periods_per_year = int(periods_per_year)
        self.vix_column = str(vix_column)
        self.name = f"vrp_{rv_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if self.vix_column not in bars.columns:
            raise KeyError(
                f"VRPFactor requires column {self.vix_column!r} on the bars "
                f"DataFrame (caller merges VIX onto the underlying). "
                f"Got columns: {list(bars.columns)}"
            )

        close = bars["close"].astype(float)
        vix = bars[self.vix_column].astype(float)

        logret = np.log(close / close.shift(1))
        rv = logret.rolling(self.rv_window).var(ddof=0) * self.periods_per_year

        iv2 = (vix / 100.0) ** 2

        return iv2 - rv
