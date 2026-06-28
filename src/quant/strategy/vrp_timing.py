"""Variance-Risk-Premium timing overlay for long equity exposure.

Economic thesis
---------------
The Bollerslev-Tauchen-Zhou (RFS 2009) variance risk premium predicts forward
equity returns positively: when the option market is paying *more* for variance
than the spot has recently realized, ex-ante expected stock returns are wide
(option buyers are paying the equity holder for bearing variance risk). When
that premium collapses or flips negative, equity tends to do poorly contemporaneously
or just afterwards: vol-sellers are bleeding and an unprotected long-equity book
is positively correlated with that bleed.

The strategy is a single-asset *timing overlay*:

  - Long the underlying ETF (SPY / QQQ / IWM / DIA) whenever the 21-day
    smoothed VRP is positive (the historical norm; equity premium intact).
  - Step aside to cash whenever the smoothed VRP falls below the exit
    threshold (the regime the literature finds adverse).

Why this differs from the strategies already in the repo
--------------------------------------------------------
- It is *not* a price-momentum signal: the trigger is an exogenous variable
  (VIX), not the asset's own past returns. It can move opposite to TSMOM
  (and historically does at vol-spike inflection points).
- It is *not* a vol-managed / vol-target strategy. Vol-targeting sizes by
  *realized* volatility, which lags. VRP uses the *forward-looking* implied
  variance and reacts before vol spikes show up in realized.
- It is *not* a calendar / pairs / cointegration trade.

Signal construction (causal, single-shift convention)
-----------------------------------------------------
At end of bar t (close known, VIX_t close known):

  RV_t  = 252 * mean_{i in (t-rv_window, t]} log(close_i/close_{i-1})^2
  IV_t  = (VIX_t / 100)^2
  VRP_t = IV_t - RV_t
  S_t   = mean_{i in (t-smooth, t]} VRP_i              # smoothed daily VRP
  S'_t  = S_{t-1}                                       # shifted: today's
                                                       # decision uses
                                                       # yesterday's signal

Position state (carried-forward, asymmetric Schmitt-style thresholds):

  long_entry_t = (S'_t > entry_thresh)
  long_exit_t  = (S'_t < exit_thresh)

With ``entry_thresh >= exit_thresh`` the rule has a hysteresis band that
prevents intraday whipsaw when smoothed VRP sits exactly on zero. The default
``entry_thresh = exit_thresh = 0.0`` gives the simplest "sign of smoothed VRP"
rule and is the only configuration claimed in the research note; the asymmetric
band is exposed for ablation.

The factor itself never peeks forward (see ``VarianceRiskPremium`` docstring).
This strategy adds one further ``.shift(1)`` so the position at bar t depends
strictly on data observable at t-1 close.

What is intentionally *not* here
--------------------------------
- No short side. When VRP is negative the strategy goes to *cash*, not short.
  Shorting an index on a vol regime is empirically painful (rallies snap back
  and the VRP signal updates with a lag); the cleanest harvest is "be in when
  you should, out when you shouldn't".
- No leverage / vol scaling. Composing with vol targeting belongs at the
  portfolio layer.
- No multi-asset basket inside the strategy. Each ETF gets its own instance.
  The basket-level Sharpe is computed from the equal-weighted average of
  per-ETF equity curves in the research harness.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.variance_premium import VarianceRiskPremium
from quant.strategy.base import Signal, Strategy


class VRPTiming(Strategy):
    """Long the underlying ETF when the smoothed VRP is positive, else flat."""

    def __init__(
        self,
        vix_close: pd.Series,
        rv_window: int = 21,
        smooth_window: int = 21,
        entry_thresh: float = 0.0,
        exit_thresh: float = 0.0,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            vix_close: VIX daily close as percent (e.g. 18.4), UTC-indexed.
            rv_window: window for realized-variance estimation. Default 21.
            smooth_window: window for smoothing the daily VRP. Default 21.
            entry_thresh: VRP threshold above which we go long. Default 0.0.
            exit_thresh: VRP threshold below which we exit. Default 0.0.
                Must satisfy ``exit_thresh <= entry_thresh``.
            periods_per_year: annualization factor for RV. Default 252.
        """
        if exit_thresh > entry_thresh:
            raise ValueError(
                f"exit_thresh ({exit_thresh}) must be <= entry_thresh ({entry_thresh})"
            )
        self._factor = VarianceRiskPremium(
            vix_close=vix_close,
            rv_window=rv_window,
            smooth_window=smooth_window,
            periods_per_year=periods_per_year,
        )
        self.entry_thresh = float(entry_thresh)
        self.exit_thresh = float(exit_thresh)
        self.name = f"vrp_timing_rv{rv_window}_s{smooth_window}_e{entry_thresh:g}_x{exit_thresh:g}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        vrp = self._factor.compute(bars).reset_index(drop=True)
        # One-bar shift: today's position uses yesterday's smoothed signal.
        signal = vrp.shift(1)

        # Indicator-based events. Where signal is NaN (start of the series or
        # gap in the VIX merge), no action.
        entry_event = (signal > self.entry_thresh).fillna(False)
        exit_event = (signal < self.exit_thresh).fillna(False)

        # State machine: carry-forward 1/0, entry wins ties (impossible when
        # exit_thresh < entry_thresh, but be safe).
        state_events = pd.Series(np.nan, index=range(n), dtype=float)
        state_events = state_events.mask(exit_event, 0.0)
        state_events = state_events.mask(entry_event, 1.0)
        state = state_events.ffill().fillna(0.0)

        # Translate state changes back to entry/exit booleans.
        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
