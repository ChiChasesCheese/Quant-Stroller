"""Growth-optimal (Kelly) sizing — the capital-allocation concern's leverage leg.

Bet the fraction of capital that maximizes expected log-growth. For a single edge that is
``f* = mu / sigma^2``; across correlated edges it is ``f* = Sigma^-1 mu`` — the same
direction as the mean-variance tangency, but read as *leverage* (how much, not just which
way). Fractional Kelly (``fraction < 1``) trades growth for drawdown control: half-Kelly
keeps three-quarters of the growth at a quarter of the variance, which is why most desks
run a fraction well below 1. Over-betting (``fraction > 1``) *lowers* growth — full Kelly
is the peak, not a floor.

Distinct from ``construction.mean_variance`` (a risk-targeted weight vector) and
``allocation.rolling_sharpe_weights`` (heuristic Sharpe-proportional pod weights): this is
the growth-rate-optimal leverage, and it reports the achievable log-growth itself.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def kelly_fraction(mean: float, variance: float) -> float:
    """Scalar Kelly fraction ``mu / sigma^2`` — the growth-optimal leverage for one edge.

    ``mean`` is the per-period excess return, ``variance`` its variance. A non-positive
    variance or a non-edge is reported as a zero bet rather than a blow-up."""
    if variance <= 0.0:
        return 0.0
    return float(mean / variance)


def _inv(cov: pd.DataFrame) -> np.ndarray:
    sigma = cov.to_numpy(dtype=float)
    try:
        return np.linalg.inv(sigma)
    except np.linalg.LinAlgError:
        return np.linalg.pinv(sigma)


def kelly_weights(mean: pd.Series, cov: pd.DataFrame, *, fraction: float = 1.0) -> pd.Series:
    """Growth-optimal weights ``fraction · Sigma^-1 mu`` over correlated edges.

    ``mean`` are per-period excess returns, ``cov`` their covariance. ``fraction`` applies
    fractional Kelly (0.5 = half-Kelly). Falls back to the pseudo-inverse on a singular
    covariance, so a degenerate (e.g. perfectly correlated) book returns finite weights
    rather than crashing."""
    cols = cov.columns
    mu = mean.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    w = fraction * (_inv(cov) @ mu)
    return pd.Series(w, index=cols)


def kelly_growth_rate(mean: pd.Series, cov: pd.DataFrame, *, fraction: float = 1.0) -> float:
    """Expected log-growth rate of the fractional-Kelly book.

    For a Gaussian edge the growth of betting ``c · Sigma^-1 mu`` is
    ``(c - c^2/2) · mu' Sigma^-1 mu``. At ``c = 1`` this is ``½ · mu' Sigma^-1 mu`` (the
    maximum, equal to ``Sharpe^2 / 2`` for a single asset); at ``c = 0.5`` it is 0.75 of
    that. The quadratic in ``c`` is why over-betting destroys growth."""
    cols = cov.columns
    mu = mean.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    quad = float(mu @ _inv(cov) @ mu)
    return (fraction - 0.5 * fraction**2) * quad
