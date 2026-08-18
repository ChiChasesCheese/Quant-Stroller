"""Black-Litterman — blend a market-equilibrium prior with active views.

Estimating expected returns directly is hopeless (tiny signal, huge noise), and a naive
mean-variance optimizer on raw estimates produces wild, unstable books. Black-Litterman (1992)
fixes both: anchor on the returns the *market* is implicitly forecasting — reverse-optimize the
cap-weighted book, ``Pi = delta * Sigma * w_mkt`` — then tilt toward your views in proportion to
their confidence. The posterior expected returns are a precision-weighted blend of prior and
views, and they feed straight into :func:`quant.portfolio.construction.mean_variance` /
:func:`research.portfolio_lab.kelly.kelly_weights`.

- :func:`implied_equilibrium_returns` — the reverse-optimization prior ``Pi``.
- :func:`black_litterman` — the posterior mean and its covariance from ``Pi``, the views
  ``P``/``Q`` and their uncertainty ``Omega``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def _inv(m: np.ndarray) -> np.ndarray:
    try:
        return np.linalg.inv(m)
    except np.linalg.LinAlgError:
        return np.linalg.pinv(m)


def implied_equilibrium_returns(
    cov: pd.DataFrame, weights: pd.Series, *, risk_aversion: float = 2.5
) -> pd.Series:
    """Reverse-optimization prior ``Pi = risk_aversion * Sigma * w`` (the market's implied views).

    Given a covariance and the (cap-)weighted market book, returns the excess returns that make
    that book mean-variance optimal — the neutral anchor Black-Litterman tilts away from. Feeding
    ``Pi`` back into :func:`mean_variance` (at the book's gross) recovers ``weights``."""
    w = weights.reindex(cov.columns).fillna(0.0).to_numpy(dtype=float)
    pi = risk_aversion * (cov.to_numpy(dtype=float) @ w)
    return pd.Series(pi, index=cov.columns)


@dataclass(frozen=True)
class BlackLittermanResult:
    """The Black-Litterman posterior: blended expected returns ``posterior_mean`` and the
    covariance of that estimate ``posterior_cov`` (the precision-weighted ``M``)."""

    posterior_mean: pd.Series
    posterior_cov: pd.DataFrame


def black_litterman(
    prior_returns: pd.Series,
    cov: pd.DataFrame,
    views: pd.DataFrame,
    view_values: pd.Series,
    *,
    tau: float = 0.05,
    omega: pd.DataFrame | pd.Series | None = None,
) -> BlackLittermanResult:
    """Black-Litterman posterior expected returns from a prior and a set of views.

    ``prior_returns`` is ``Pi`` (e.g. from :func:`implied_equilibrium_returns`); ``cov`` is the
    asset covariance ``Sigma``. Each row of ``views`` (``k x N``, a pick matrix ``P``) with its
    ``view_values`` (``Q``) expresses a view: an absolute view (one 1) or a relative view (e.g.
    ``+1``/``-1``). ``views`` columns align to ``cov`` by label; ``view_values`` is paired with the
    ``views`` rows *positionally* (row i ↔ ``Q[i]``), so order the two consistently. ``tau`` scales
    the prior's uncertainty ``tau*Sigma``; ``omega`` is the view
    uncertainty (diagonal — a matrix, a vector, or ``None`` for the He-Litterman default
    ``diag(P tau*Sigma P')``, where a view's uncertainty matches the prior variance of its
    portfolio). The posterior mean is the precision-weighted blend

        mu_BL = M [ (tau*Sigma)^-1 Pi + P' Omega^-1 Q ],   M = [ (tau*Sigma)^-1 + P' Omega^-1 P ]^-1

    With no views it returns the prior; with a near-certain view (tiny ``omega``) the posterior
    satisfies ``P mu_BL = Q``."""
    cols = cov.columns
    sigma = cov.to_numpy(dtype=float)
    pi = prior_returns.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    tau_sigma = tau * sigma
    tau_sigma_inv = _inv(tau_sigma)

    if views is None or len(views) == 0:
        m = _inv(tau_sigma_inv)
        return BlackLittermanResult(
            pd.Series(pi, index=cols), pd.DataFrame(m, index=cols, columns=cols)
        )

    p = views.reindex(columns=cols).fillna(0.0).to_numpy(dtype=float)  # k x N
    q = view_values.to_numpy(dtype=float)  # k
    if omega is None:
        omega_m = np.diag(np.diag(p @ tau_sigma @ p.T))
    else:
        omega_arr = omega.to_numpy(dtype=float)
        omega_m = np.diag(omega_arr) if omega_arr.ndim == 1 else omega_arr
    omega_inv = _inv(omega_m)

    precision = tau_sigma_inv + p.T @ omega_inv @ p
    m = _inv(precision)
    mu = m @ (tau_sigma_inv @ pi + p.T @ omega_inv @ q)
    return BlackLittermanResult(
        pd.Series(mu, index=cols), pd.DataFrame(m, index=cols, columns=cols)
    )
