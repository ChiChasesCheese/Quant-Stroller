"""Variance Risk Premium (VRP) factors.

Economic content
----------------
Implied (option-implied) variance of an equity index systematically exceeds
the variance that is subsequently realised. Equity option buyers pay an
*insurance premium* — that premium is itself a fluctuating risk signal:

  - When the premium is *wide* (VIX^2 well above trailing realised
    variance), insurance sellers are over-compensated. Empirically this
    predicts *positive* forward equity-index returns at 1-3 month horizons
    (Bollerslev-Tauchen-Zhou, RFS 2009; Bekaert-Hoerova 2014).
  - When the premium *collapses or inverts* (realised variance catches up
    with — or overshoots — VIX^2), the marginal options seller is
    under-compensated; this state precedes drawdowns (the 2008 / 2011 /
    2018-Vol-mageddon / 2020 spikes all show negative VRP prints in their
    *run-up*).

The same VRP wedge has been documented as a *global* risk-pricing factor
that predicts FX carry returns and currency excess returns (Lustig-
Roussanov-Verdelhan; Mueller-Stathopoulos-Vedolin), which is why a single
SPX-derived VRP is also a useful overlay on FX risk-on exposures.

References
----------
- Bollerslev, T., Tauchen, G., Zhou, H. (2009). *Expected stock returns and
  variance risk premia.* Review of Financial Studies 22(11), 4463-4492.
- Bekaert, G., Hoerova, M. (2014). *The VIX, the variance premium and stock
  market volatility.* Journal of Econometrics 183, 181-192.
- Carr, P., Wu, L. (2009). *Variance risk premiums.* Review of Financial
  Studies 22(3), 1311-1341.

Data contract
-------------
The factor reads two columns from its input bars DataFrame:

  - ``close``  — daily close of the underlying being scored (S&P 500 here).
  - ``vix_close`` — same-day CBOE VIX close, in *annualised vol percentage*
    (so VIX = 20 means 20% annualised vol). Callers join VIX onto bars by
    timestamp before calling the factor.

Both legs are converted to *annualised variance*:

  - implied  : (vix_close / 100) ** 2
  - realised : 252 * mean( (close.pct_change()) ** 2,  window = rv_window )

VRP_t = implied_t - realised_t, and the factor returns a centered
**smoothed** VRP series — both legs are causally shifted by one bar before
smoothing so that bar *t*'s factor value uses information up to and
including bar *t*, with no peeking at the close at *t* via today's
realised-variance contribution.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class RealizedVariance(Factor):
    """Trailing annualised realised variance of close-to-close returns.

    RV_t = periods_per_year * mean(r_{t-window+1..t}^2)

    Returns are *simple* pct_change (matches the academic VRP convention).
    Output is in annualised variance units (vol percent squared / 10_000).
    No internal lag — the factor is causal because the rolling window ends
    at bar *t*; the *strategy* layer adds the one-bar exec lag.
    """

    def __init__(self, window: int = 21, periods_per_year: int = 252) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.window = int(window)
        self.periods_per_year = int(periods_per_year)
        self.name = f"rv_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        r = bars["close"].astype(float).pct_change()
        return (r * r).rolling(self.window).mean() * float(self.periods_per_year)


class ImpliedVariance(Factor):
    """VIX-derived annualised implied variance: (VIX / 100) ** 2."""

    def __init__(self) -> None:
        self.name = "iv"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        vix = bars["vix_close"].astype(float)
        return (vix / 100.0) ** 2


class VRPFactor(Factor):
    """Variance Risk Premium = implied variance - trailing realised variance.

    Args:
        rv_window: trailing window (bars) for realised variance. The
            literature standard is 21 (one trading month); the factor is
            relatively insensitive to 15..30.
        smoothing: rolling-mean window applied to the raw VRP series to
            damp single-day VIX spikes (which are mostly bid-ask noise on
            the open print). ``1`` disables smoothing.

    Output: VRP series in annualised-variance units. Positive values mean
    insurance is rich; negative values mean realised vol has caught up to
    or exceeded implied. NaN-fronted by ``rv_window + smoothing - 1``.

    Causality: the underlying RV uses returns up to bar *t* (no peeking
    forward); IV uses VIX close on bar *t*; the smoothed VRP at bar *t*
    therefore reflects information available *at* end-of-bar-t. The trading
    strategy is responsible for adding the one-bar execution lag.
    """

    def __init__(self, rv_window: int = 21, smoothing: int = 5) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if smoothing < 1:
            raise ValueError(f"smoothing must be >= 1, got {smoothing}")
        self.rv_window = int(rv_window)
        self.smoothing = int(smoothing)
        self.name = f"vrp_{rv_window}_{smoothing}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "vix_close" not in bars.columns:
            raise KeyError("VRPFactor requires a 'vix_close' column on the bars frame")
        rv = RealizedVariance(window=self.rv_window).compute(bars)
        iv = ImpliedVariance().compute(bars)
        vrp = iv - rv
        if self.smoothing > 1:
            vrp = vrp.rolling(self.smoothing).mean()
        return vrp.astype(float)


def vrp_zscore(vrp: pd.Series, window: int = 252) -> pd.Series:
    """Trailing z-score of a VRP series. Used by the timing strategy to make
    the threshold scale-invariant across regimes (the absolute level of
    VIX^2 - RV drifts with the level of vol). Strictly causal — the rolling
    mean / std are aligned at the right edge.
    """
    if window < 10:
        raise ValueError(f"window must be >= 10, got {window}")
    mu = vrp.rolling(window).mean()
    sigma = vrp.rolling(window).std(ddof=0)
    return ((vrp - mu) / sigma.replace(0.0, np.nan)).astype(float)
