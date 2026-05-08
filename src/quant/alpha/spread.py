"""Spread factors for pairs / cointegration strategies.

The Engle-Granger pairs-trading recipe:
  1. Pick two assets A, B that are economically related (same sector, same
     index, share a common risk factor).
  2. Regress ``log(A_t)`` on ``log(B_t)`` to get a hedge ratio ``β``. The
     residual ``ε_t = log(A_t) - β · log(B_t)`` is the *spread*.
  3. If ε_t is stationary (mean-reverting), trade z-score reversion around
     zero on it: long the spread when ε is low, short when high.

In practice, a single full-sample β fits and forgets — and pairs go in and
out of cointegration as the world moves. This module therefore exposes
**rolling**, strictly-causal versions of β and the spread, plus a
**rolling z-score** factor that combines them. Each is shifted so that the
value at bar t depends only on bars strictly before t (no peeking).

Implementation notes
--------------------
- ``rolling_log_beta`` uses a rolling OLS via the closed form
  β = Cov(log_a, log_b) / Var(log_b). Faster than statsmodels and dependency-
  free; matches statsmodels.OLS to ~1e-12 on synthetic data.
- The intercept is implicit — we *don't* center the residual back at zero.
  Whatever the historical mean of ``log_a - β·log_b`` is, the rolling
  z-score subtracts it. So a non-zero mean residual is absorbed by the
  z-score and does not bias entries.
- Both factors return a Series the same length as the input panel. Leading
  positions are NaN until enough history is available for both the β
  window *and* the z-score window. Strategies must tolerate that NaN
  region (treat NaN as "no signal", don't trade).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def rolling_log_beta(
    log_a: pd.Series,
    log_b: pd.Series,
    window: int,
) -> pd.Series:
    """Rolling OLS slope of log_a regressed on log_b over the past ``window``
    observations, strictly causal (the value at bar t uses bars ≤ t).

    β_t = Cov_w(log_a, log_b)_t / Var_w(log_b)_t

    Returns a Series the same length as the inputs, with NaN for the leading
    ``window - 1`` bars. To use β as a causal hedge ratio at bar t for a
    decision executed at t+1, the caller should ``.shift(1)`` it.

    The closed-form covariance/variance ratio is identical to a regression
    with an intercept term: the intercept is absorbed when one later
    z-scores the residual, so we don't need to fit it explicitly.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    a = log_a.astype(float)
    b = log_b.astype(float)
    cov = a.rolling(window).cov(b)
    var = b.rolling(window).var()
    # Var ≈ 0 → β explodes / is meaningless. Mask to NaN; downstream code
    # will treat NaN as "no signal" and stay flat.
    beta = cov / var.replace(0, np.nan)
    return beta


def rolling_spread(
    log_a: pd.Series,
    log_b: pd.Series,
    beta_window: int,
) -> pd.Series:
    """Spread series ``log_a_t - β_{t-1} · log_b_t``.

    The β is rolled over the past ``beta_window`` bars and **shifted by 1**,
    so the spread at bar t uses *only* β estimated from bars ≤ t-1. This
    eliminates one of the most common pairs-trading look-ahead bugs (using
    today's bar inside today's β estimate).

    Note: log_b_t is itself observable at bar t, so a strategy that decides
    to trade at bar t and executes at bar t+1 is fully causal.
    """
    beta = rolling_log_beta(log_a, log_b, beta_window).shift(1)
    return log_a - beta * log_b


def rolling_zscore(
    series: pd.Series,
    window: int,
) -> pd.Series:
    """Causal rolling z-score: ``(x_t - μ_{t-1}) / sigma_{t-1}``.

    The mean and stdev windows end at t-1 — today's value does not enter
    its own normalization (that would shrink extremes spuriously). Common
    bug: ``rolling(w).mean()`` includes x_t; you must ``.shift(1)`` first.

    Returns NaN where the rolling stdev is zero (constant window) — the
    strategy must treat NaN as no-signal.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    mu = series.rolling(window).mean().shift(1)
    sd = series.rolling(window).std(ddof=0).shift(1)
    sd = sd.where(sd > 0, np.nan)
    return (series - mu) / sd


def half_life(spread: pd.Series) -> float:
    """Estimate the mean-reversion half-life of a spread series via the
    AR(1) coefficient on the differenced spread:

        Δs_t = alpha + φ · s_{t-1} + ε_t,    half_life = -ln(2) / ln(1 + φ)

    Returns ``np.inf`` if φ ≥ 0 (no mean reversion) or if the regression
    cannot be fit (too few non-NaN bars). This is the textbook
    Ornstein-Uhlenbeck calibration on a discrete time series.

    Used as a diagnostic / regime filter, not inside the main signal:
    a half-life > 60 days on a 252-day window is the standard
    "this pair has decoupled" warning.
    """
    s = spread.dropna()
    if len(s) < 10:
        return float("inf")
    s_lag = s.shift(1).dropna()
    ds = s.diff().dropna()
    s_lag, ds = s_lag.align(ds, join="inner")
    if len(s_lag) < 10 or s_lag.std() == 0:
        return float("inf")
    # OLS slope via closed form (no intercept matters; we centre via mean)
    x = s_lag - s_lag.mean()
    y = ds - ds.mean()
    var = float((x * x).sum())
    if var == 0:
        return float("inf")
    phi = float((x * y).sum() / var)
    if phi >= 0:
        return float("inf")
    return float(-np.log(2.0) / np.log(1.0 + phi))
