"""Pairs-trading spread z-score factor.

Given a bars frame with two close columns (``close`` = leg A, ``close_b`` =
leg B), compute the rolling z-score of the log-price spread after a causal
rolling-OLS hedge-ratio estimation. All inputs are strictly backward-looking,
so the resulting series at bar *t* is invariant to data observed after *t*.

Math
----
Let :math:`a_t = \\ln P^A_t`, :math:`b_t = \\ln P^B_t`. Over a rolling
window of length :math:`L` ending at bar :math:`t-1`, run the regression

.. math::

    a_s = \\alpha_t + \\beta_t b_s + \\varepsilon_s

and form the log spread :math:`s_t = a_t - \\beta_t b_t`. The z-score is then

.. math::

    z_t = (s_t - \\mu_t) / \\sigma_t

where :math:`\\mu_t, \\sigma_t` are rolling mean and std of :math:`s` over a
``zscore_window`` ending at :math:`t-1`. Both windows are shifted by 1 bar
so that the factor at :math:`t` never uses :math:`a_t` or :math:`b_t` to
update :math:`\\beta` or the spread moments — only to evaluate the level
:math:`s_t` against them. This is the Engle-Granger residual interpretation
(Engle & Granger 1987) with a strictly causal rolling refit.

References
----------
- Engle, R. & Granger, C. (1987). *Co-integration and error correction:
  representation, estimation, and testing*. Econometrica 55(2).
- Vidyamurthy, G. (2004). *Pairs Trading: Quantitative Methods and
  Analysis*. Wiley.
- Gatev, Goetzmann & Rouwenhorst (2006). *Pairs Trading: Performance of
  a Relative-Value Arbitrage Rule*. RFS 19(3).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def rolling_ols_beta(
    y: pd.Series,
    x: pd.Series,
    window: int,
) -> pd.Series:
    """Causal rolling-OLS slope of ``y`` on ``x`` over ``window`` past bars.

    Returns a series of slopes :math:`\\beta_t = \\mathrm{cov}(y, x)/
    \\mathrm{var}(x)` computed on the window ending at *t-1* (strictly past).
    The intercept is implied (we centre y and x within the window) but
    discarded — pairs trading hedges only on the slope.

    Edges: for ``t < window``, beta is NaN. If the window's ``var(x)`` is
    zero (degenerate constant leg), beta is NaN.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    y_p = y.shift(1)
    x_p = x.shift(1)
    mean_x = x_p.rolling(window).mean()
    mean_y = y_p.rolling(window).mean()
    mean_xy = (x_p * y_p).rolling(window).mean()
    mean_xx = (x_p * x_p).rolling(window).mean()
    var_x = mean_xx - mean_x * mean_x
    cov_xy = mean_xy - mean_x * mean_y
    beta = cov_xy / var_x.where(var_x > 0)
    return beta


class SpreadZScore(Factor):
    """Rolling z-score of the log-price spread between two assets.

    Args:
        beta_window: rolling-OLS window for hedge ratio estimation. The
            standard Vidyamurthy / Gatev choice is 60-90 trading days.
        zscore_window: rolling mean/std window for the z-score. Shorter
            than ``beta_window`` so the spread is normalized faster than
            the hedge ratio drifts. 20-30 is typical.
        leg_b_col: name of the secondary close column inside the bars
            frame. Defaults to ``"close_b"``; override if a caller stores
            the hedge leg under a different name (e.g. ``"close_qqq"``).

    Inputs / outputs:
        Input bars frame must contain ``close`` (leg A) and a numeric
        ``leg_b_col`` (leg B). Output is a pandas Series aligned on the
        bars index, with leading NaNs through the warm-up period.
    """

    def __init__(
        self,
        beta_window: int = 60,
        zscore_window: int = 30,
        leg_b_col: str = "close_b",
    ) -> None:
        if beta_window < 2:
            raise ValueError(f"beta_window must be >= 2, got {beta_window}")
        if zscore_window < 2:
            raise ValueError(f"zscore_window must be >= 2, got {zscore_window}")
        self.beta_window = int(beta_window)
        self.zscore_window = int(zscore_window)
        self.leg_b_col = str(leg_b_col)
        self.name = f"spread_z_{beta_window}_{zscore_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if self.leg_b_col not in bars.columns:
            raise ValueError(
                f"SpreadZScore requires column {self.leg_b_col!r} in bars; "
                f"got columns {list(bars.columns)}"
            )
        a = bars["close"].astype(float).reset_index(drop=True)
        b = bars[self.leg_b_col].astype(float).reset_index(drop=True)
        # Positive-only price input is required because we take logs.
        # NaN propagates; non-positive ⇒ NaN (treated as missing).
        log_a = np.log(a.where(a > 0))
        log_b = np.log(b.where(b > 0))
        beta = rolling_ols_beta(log_a, log_b, self.beta_window)
        spread = log_a - beta * log_b
        # Rolling z-score statistics: causal (shift by 1) so today's
        # spread is not part of its own normalization window.
        sp_prev = spread.shift(1)
        mu = sp_prev.rolling(self.zscore_window).mean()
        sd = sp_prev.rolling(self.zscore_window).std(ddof=0)
        z = (spread - mu) / sd.where(sd > 0)
        return z
