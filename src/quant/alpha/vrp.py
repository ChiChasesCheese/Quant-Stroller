"""Variance Risk Premium factor.

VRP_t  =  implied_var_t  -  realized_var_t
       =  (VIX_t / 100)^2  -  RV_t

where ``RV_t`` is the trailing-N-day annualized realized variance of the
underlying. Both terms are *annualized* and expressed in decimal squared
(e.g. 20% annual vol → variance 0.04), so VRP is on a directly comparable
scale across regimes.

Economic mechanism
------------------
Bollerslev, Tauchen & Zhou (2009 RFS); Bekaert & Hoerova (2014 JoF); Carr &
Wu (2009 RFS). The variance risk premium is what market participants pay
*over and above* realized variance to be hedged against volatility shocks.

  - When VRP is **high** (insurance buyers paying a fat premium), forward
    equity returns tend to be **positive**: the underwriter (vol seller)
    earns its premium, and the underlying drifts up in calm regimes that
    don't realize the implied risk.
  - When VRP **collapses or turns negative** (realized > implied — vol
    surprise), forward equity returns tend to be **negative**: the
    insurance market has been "blown" and the underlying is usually being
    hit at the same time.

This is the only signal in the repo that uses VIX directly. It is not a
trend or momentum reading; it is a regime indicator built from
option-implied vs realized variance — a different exposure entirely from
the existing trend/momentum/pairs book. See ``research/SCOUT_INBOX.md``
lead C2 for the original triage.

Causality
---------
RV at bar t uses returns through bar t (the squared-return of the day is
known at the close). VIX at bar t is the closing print. Both are observable
at the bar-t close; the consumer (``VRPTiming`` strategy) lags the signal
one bar before acting, so positions held during bar t+1 are determined by
information through bar t.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class VRP(Factor):
    """Variance Risk Premium = implied_var - realized_var (annualized decimal^2).

    Input bars must include a column ``iv`` containing the *annualized vol*
    decimal forecast for the underlying (e.g. ``VIX / 100`` for SPY). The
    caller is responsible for merging the option-implied series onto the
    underlying's bars on date — keeping that merge outside the factor lets
    one factor implementation serve SPY+VIX, QQQ+VXN, etc.

    Args:
        rv_window: trailing window (bars) for the realized-variance estimate.
            Default 21 ≈ 1 trading month, matching the horizon VIX represents.
        periods_per_year: annualization factor. 252 for daily equity bars.
    """

    def __init__(self, rv_window: int = 21, periods_per_year: int = 252) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")
        self.rv_window = int(rv_window)
        self.periods_per_year = int(periods_per_year)
        self.name = f"vrp_{rv_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "iv" not in bars.columns:
            raise KeyError(
                "VRP requires bars to have an 'iv' column (annualized vol decimal, e.g. VIX/100)"
            )
        close = bars["close"].astype(float)
        iv = bars["iv"].astype(float)
        logret = np.log(close / close.shift(1))
        rv = (logret**2).rolling(self.rv_window).sum() * (self.periods_per_year / self.rv_window)
        iv2 = iv**2
        return iv2 - rv
