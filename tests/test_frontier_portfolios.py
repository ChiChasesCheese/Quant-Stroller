"""Tests-as-spec for the two closed-form frontier portfolios that needed no return forecast.

- minimum_variance: w ∝ Sigma^-1 1 — the global minimum-variance book, the leftmost point of the
  efficient frontier. Needs only the covariance (no mu), which is why it is the robust default.
- maximum_diversification: w ∝ Sigma^-1 sigma (Choueifaty) — the book that maximizes the
  diversification ratio, the construction counterpart to the diversification_ratio metric.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import (
    maximum_diversification,
    minimum_variance,
    risk_parity,
)


def _cov(corr: np.ndarray, vols: list[float], names: list[str]) -> pd.DataFrame:
    d = np.diag(vols)
    return pd.DataFrame(d @ corr @ d, index=names, columns=names)


def _var(w: pd.Series, cov: pd.DataFrame) -> float:
    v = w.reindex(cov.columns).to_numpy()
    return float(v @ cov.to_numpy() @ v)


def _corr_cov() -> pd.DataFrame:
    names = list("abcd")
    rng = np.random.default_rng(1)
    a = rng.normal(size=(4, 4))
    return pd.DataFrame(a @ a.T / 5 + np.eye(4) * 0.02, index=names, columns=names)


# ---- minimum variance -------------------------------------------------------


def test_min_variance_weights_sum_to_one() -> None:
    assert abs(minimum_variance(_corr_cov()).sum() - 1.0) < 1e-9


def test_min_variance_is_inverse_variance_when_uncorrelated() -> None:
    names = list("abc")
    cov = _cov(np.eye(3), [0.2, 0.1, 0.3], names)
    w = minimum_variance(cov)
    inv_var = pd.Series([1 / 0.04, 1 / 0.01, 1 / 0.09], index=names)
    assert np.allclose(w.to_numpy(), (inv_var / inv_var.sum()).to_numpy())


def test_min_variance_has_the_lowest_variance() -> None:
    cov = _corr_cov()
    gmv = minimum_variance(cov)
    eq = pd.Series(0.25, index=cov.columns)
    assert _var(gmv, cov) <= _var(eq, cov) + 1e-12
    assert _var(gmv, cov) <= _var(risk_parity(cov), cov) + 1e-12


def test_min_variance_survives_a_singular_covariance() -> None:
    names = ["a", "b"]
    cov = pd.DataFrame([[0.04, 0.04], [0.04, 0.04]], index=names, columns=names)  # rank 1
    assert np.isfinite(minimum_variance(cov).to_numpy()).all()


# ---- maximum diversification ------------------------------------------------


def test_max_div_weights_sum_to_one() -> None:
    assert abs(maximum_diversification(_corr_cov()).sum() - 1.0) < 1e-9


def test_max_div_is_inverse_vol_when_uncorrelated() -> None:
    names = list("abc")
    cov = _cov(np.eye(3), [0.2, 0.1, 0.3], names)
    w = maximum_diversification(cov)
    inv_vol = pd.Series([1 / 0.2, 1 / 0.1, 1 / 0.3], index=names)
    assert np.allclose(w.to_numpy(), (inv_vol / inv_vol.sum()).to_numpy())


def _signed_dr(w: pd.Series, cov: pd.DataFrame) -> float:
    # the analytical (signed) diversification ratio the MDP maximizes: w'sigma / sqrt(w'Sigma w)
    v = w.reindex(cov.columns).to_numpy()
    s = np.sqrt(np.diag(cov.to_numpy()))
    return float(v @ s / np.sqrt(v @ cov.to_numpy() @ v))


def test_max_div_maximizes_the_signed_diversification_ratio() -> None:
    # Sigma^-1 sigma is the analytical maximizer of the (signed) diversification ratio; it beats
    # every other fully-invested book. (The diversification_ratio metric uses |w|, which only
    # coincides with the signed ratio for a long-only book — a real distinction once shorts appear.)
    cov = _corr_cov()
    mdp = maximum_diversification(cov)
    dr_mdp = _signed_dr(mdp, cov)
    for other in (
        pd.Series(0.25, index=cov.columns),
        risk_parity(cov),
        minimum_variance(cov),
    ):
        assert dr_mdp >= _signed_dr(other, cov) - 1e-9


def test_max_div_survives_a_singular_covariance() -> None:
    names = ["a", "b"]
    cov = pd.DataFrame([[0.04, 0.04], [0.04, 0.04]], index=names, columns=names)
    assert np.isfinite(maximum_diversification(cov).to_numpy()).all()
