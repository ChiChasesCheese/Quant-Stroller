"""Variance Risk Premium (VRP) factor.

Economic mechanism
------------------
Option-implied variance (VIX^2/100^2 in annualized terms) is on average higher
than the variance the underlying then actually realizes — vol sellers earn the
spread. The *level* of that spread fluctuates and is, by itself, predictive of
forward equity returns:

  - Bollerslev, Tauchen & Zhou (RFS 2009), "Expected Stock Returns and Variance
    Risk Premia". They run monthly forward-return regressions on the variance
    risk premium VRP_t = IV^2_t - RV^2_t and find a positive, significant beta.
    Intuitively: when investors price uncertainty very high relative to what
    has actually been realized recently, expected forward returns are high
    (compensation for bearing variance risk).
  - The same story shows up in Drechsler-Yaron (2011) — VRP loads on
    consumption-uncertainty shocks and a representative agent demands a premium
    for those shocks.

For a *timing* application, the signal is read directly:

  - Large positive VRP -> stay long equity (vol buyers are overpaying; insurance
    is rich; ex-ante risk premium is wide).
  - VRP collapsing or negative -> step aside. Either implied vol has crashed
    (no premium left to harvest) or realized vol has caught up / overtaken
    implied (a regime where vol-sellers tend to be bleeding).

Definition (causal)
-------------------
At end of day t:

  IV^2_t = (VIX_t / 100)^2                                       # annualized implied variance
  RV^2_t = 252 * mean_{i in (t-W, t]} ( ln(close_i / close_{i-1}) )^2
  VRP_t  = IV^2_t - RV^2_t
  signal_t = mean_{i in (t-S, t]} VRP_i                           # 21-day smoothed

Both legs use only data through bar t. The strategy that consumes this signal
must additionally shift by one bar before acting on it (the standard "today's
decision uses yesterday's signal" discipline).

Why not VRP^2 / monthly horizon
-------------------------------
The published B-T-Z form is monthly, but on a daily bar a 21-day smoothing of
the daily VRP carries the same information with finer granularity (and lets the
strategy react to a regime change inside the month). The *sign* of smoothed VRP
maps directly to the predicted sign of forward returns.

What is intentionally *not* here
--------------------------------
- No options-chain dependence: we take VIX as given (it's a published index).
- No volatility-of-VIX or term-structure: this is the simplest one-factor
  formulation. Term-structure tilts (VIX/VXV) are a different signal family
  and would be a separate factor.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class VarianceRiskPremium(Factor):
    """Smoothed VRP_t = mean over S days of (IV^2 - RV^2).

    Parameters
    ----------
    vix_close : pd.Series
        VIX daily close, indexed by ``DatetimeIndex`` (UTC). Values are the
        index level in percent (e.g. ``18.4`` not ``0.184``). Aligned onto the
        bars by a left-join on the timestamp column.
    rv_window : int
        Rolling window (in bars) used to estimate realized variance from log
        returns of the bars' ``close``. Default 21 (~ one trading month, to
        match the 30-day VIX horizon).
    smooth_window : int
        Rolling window over which the daily VRP is averaged. Default 21.
    periods_per_year : int
        Annualization factor for realized variance. Default 252.

    Notes
    -----
    The returned series is in *annualized variance units*. A typical "healthy"
    regime sits in the range ``+0.005`` to ``+0.03``; a VRP collapse below zero
    is unusual and clusters around crises.
    """

    def __init__(
        self,
        vix_close: pd.Series,
        rv_window: int = 21,
        smooth_window: int = 21,
        periods_per_year: int = 252,
    ) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if smooth_window < 1:
            raise ValueError(f"smooth_window must be >= 1, got {smooth_window}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if not isinstance(vix_close.index, pd.DatetimeIndex):
            raise TypeError("vix_close must be indexed by a DatetimeIndex")
        self.vix_close = vix_close.astype(float).sort_index()
        self.rv_window = int(rv_window)
        self.smooth_window = int(smooth_window)
        self.periods_per_year = int(periods_per_year)
        self.name = f"vrp_{rv_window}_{smooth_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        n = len(bars)
        if n == 0:
            return pd.Series(dtype=float, name=self.name)

        # Align VIX onto bars' timestamps. Drop tz before merging to avoid a
        # mismatch when bars' ts is naive while VIX is tz-aware (or vice versa);
        # the index alone is what matters for joining day-on-day.
        ts = pd.to_datetime(bars["ts"]).copy()
        if ts.dt.tz is not None:
            ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
        ts = ts.dt.normalize()

        vix_idx = self.vix_close.index
        if vix_idx.tz is not None:
            vix_idx = vix_idx.tz_convert("UTC").tz_localize(None)
        vix_norm = pd.Series(self.vix_close.to_numpy(), index=vix_idx.normalize())
        # Collapse intraday duplicates if any (keep last quote of the day).
        vix_norm = vix_norm[~vix_norm.index.duplicated(keep="last")]

        vix_on_bars = vix_norm.reindex(ts.to_numpy()).to_numpy()

        # Annualized implied variance (decimal).
        iv2 = (vix_on_bars / 100.0) ** 2

        # Realized variance from bars' close.
        close = bars["close"].astype(float).to_numpy()
        # log-returns, leading NaN, no lookahead.
        with np.errstate(divide="ignore", invalid="ignore"):
            logret = np.log(close[1:] / close[:-1])
        logret_full = np.concatenate([[np.nan], logret])
        rv_daily = pd.Series(logret_full**2)
        rv_ann = (
            rv_daily.rolling(self.rv_window, min_periods=self.rv_window).mean()
            * self.periods_per_year
        )

        vrp_daily = iv2 - rv_ann.to_numpy()
        vrp_smoothed = (
            pd.Series(vrp_daily).rolling(self.smooth_window, min_periods=self.smooth_window).mean()
        )
        return vrp_smoothed.rename(self.name).reset_index(drop=True)
