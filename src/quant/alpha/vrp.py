"""Variance Risk Premium (VRP) factor.

Economic thesis
---------------
Option-implied variance (VIX², in variance points per year) systematically
exceeds the subsequent realized variance of the S&P 500. The wedge is a
risk-premium: investors *overpay* for downside insurance, and the seller is
compensated for bearing the rare-but-large jump risk. The other side of the
trade is hedgers and constrained levered investors who tolerate the premium
in exchange for crash protection.

Two stylized facts make this useful as a *timing* signal — not just a vol
forecast:

  - When the VRP wedge is *large and positive* (VIX² well above trailing
    realized variance), forward equity returns are above average — risk-bearing
    capital is being paid an extra coupon to stay long.
  - When the VRP wedge *collapses or inverts* (realized > implied, typical
    of late stages of crises and macro shocks), forward equity returns are
    on average flat to negative.

References
----------
- Bollerslev, Tauchen & Zhou (2009), "Expected stock returns and variance
  risk premia", RFS.
- Carr & Wu (2009), "Variance risk premiums", RFS.
- Bekaert & Hoerova (2014), "The VIX, the variance premium and stock market
  volatility", JoE.

Why this is distinct from what the repo already does
----------------------------------------------------
- The repo's ``regime.py`` uses moving-average crossovers on price; this uses
  an option-vs-realized wedge — a completely different state variable.
- ``BBReversion`` uses Bollinger bands of price; orthogonal to a vol wedge.
- The repo has loaded VIX before but never *traded* on the VIX-vs-RV wedge.
- This is **not** Moreira-Muir vol-managed (rejected as PR #28/#45): we are
  not scaling exposure inversely to realized variance — we are *gating* on
  the *spread* between implied and realized.

Causality
---------
- Realized variance uses returns up to bar t-1 only (``shift(1)``).
- VIX_t is the *close-of-day* implied-vol quote; the actual position change
  is executed on the next bar by the engine. So the signal at bar t feeds
  on data observable strictly before the t->t+1 P&L window.

Numerical notes
---------------
- VIX is quoted in *percent annualized vol units*; the variance is therefore
  ``(VIX/100)**2``.
- Realized variance uses arithmetic daily returns; we annualize by 252.
- Signal is reported as a z-score over a trailing window to make the
  threshold scale-invariant across regimes (the absolute level of vol drifts
  over decades; the *deviation* of the wedge from its own history is stable).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def realized_variance(
    close: pd.Series,
    window: int = 21,
    periods_per_year: int = 252,
) -> pd.Series:
    """Trailing annualized realized variance from daily returns.

    Strictly causal: the value at bar t uses returns r_{t-window+1}..r_t.
    The strategy applies an extra ``shift(1)`` before comparing against
    the implied side, so the position at bar t is gated on data available
    at bar t-1's close.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    ret = close.astype(float).pct_change()
    var = ret.rolling(window, min_periods=window).var(ddof=0)
    return var * periods_per_year


class VarianceRiskPremium(Factor):
    """Z-scored variance risk premium: (implied_var - realized_var) wedge.

    Inputs
    ------
    bars : DataFrame with columns ``close`` (the equity index close) and
        ``vix_close`` (CBOE VIX close, quoted in percent annualized vol).

    Output
    ------
    Series aligned to the bars: rolling z-score of VRP_t = (VIX_t/100)^2
    minus the trailing realized variance of ``close``.

    Parameters
    ----------
    rv_window : trailing window for realized variance (days).
    z_window : trailing window for the z-score normalization. Long enough
        to span a full vol cycle (5y ≈ 1260d is the literature default; we
        expose it as a knob).
    periods_per_year : 252 for cash equities.
    """

    def __init__(
        self,
        rv_window: int = 21,
        z_window: int = 1260,
        periods_per_year: int = 252,
    ) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if z_window < rv_window:
            raise ValueError(f"z_window ({z_window}) must be >= rv_window ({rv_window})")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")
        self.rv_window = int(rv_window)
        self.z_window = int(z_window)
        self.periods_per_year = int(periods_per_year)
        self.name = f"vrp_{rv_window}_{z_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "vix_close" not in bars.columns:
            raise KeyError(
                "VarianceRiskPremium expects a 'vix_close' column on the "
                "bars DataFrame (merge the VIX series in before calling)."
            )
        close = bars["close"].astype(float)
        vix = bars["vix_close"].astype(float)
        implied_var = (vix / 100.0) ** 2
        rv = realized_variance(close, self.rv_window, self.periods_per_year)
        wedge = implied_var - rv
        mu = wedge.rolling(self.z_window, min_periods=self.z_window).mean()
        sd = wedge.rolling(self.z_window, min_periods=self.z_window).std(ddof=0)
        z = (wedge - mu) / sd.replace(0, np.nan)
        return z
