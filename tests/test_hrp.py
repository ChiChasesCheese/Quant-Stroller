"""Tests-as-spec for Hierarchical Risk Parity (Lopez de Prado 2016).

HRP is the modern portfolio-construction method the research brief flags: tree-cluster the
correlation matrix, quasi-diagonalize, then allocate by recursive bisection — no covariance
inversion, so it survives ill-conditioned/singular matrices that mean_variance cannot.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import hierarchical_risk_parity


def _cov(corr: np.ndarray, vols: list[float], names: list[str]) -> pd.DataFrame:
    d = np.diag(vols)
    return pd.DataFrame(d @ corr @ d, index=names, columns=names)


def test_weights_are_long_only_and_sum_to_one() -> None:
    names = list("abcd")
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, (4, 4))
    cov = pd.DataFrame(a @ a.T + np.eye(4), index=names, columns=names)
    w = hierarchical_risk_parity(cov)
    assert abs(w.sum() - 1.0) < 1e-9
    assert (w >= -1e-12).all()


def test_uncorrelated_equal_vol_is_near_equal_weight() -> None:
    names = list("abcd")
    cov = _cov(np.eye(4), [0.1, 0.1, 0.1, 0.1], names)
    w = hierarchical_risk_parity(cov)
    assert np.allclose(w.to_numpy(), 0.25, atol=1e-9)  # n=4 -> exact 1/4 each


def test_lower_vol_asset_gets_more_weight() -> None:
    names = ["calm", "wild"]
    cov = _cov(np.eye(2), [0.05, 0.20], names)  # wild has 4x the vol
    w = hierarchical_risk_parity(cov)
    assert w["calm"] > w["wild"]  # inverse-variance tilt


def test_survives_a_singular_covariance() -> None:
    # two perfectly-identical assets -> singular covariance: mean_variance would crash on the
    # inversion; HRP never inverts, so it must return valid weights
    names = ["a", "b"]
    cov = pd.DataFrame([[1e-4, 1e-4], [1e-4, 1e-4]], index=names, columns=names)
    w = hierarchical_risk_parity(cov)
    assert abs(w.sum() - 1.0) < 1e-9
    assert np.isfinite(w.to_numpy()).all()


def test_redundant_cluster_is_downweighted_vs_independent() -> None:
    # a, b are highly correlated (a redundant cluster); c is independent. HRP should not let
    # the correlated pair dominate the way naive inverse-vol would.
    names = ["a", "b", "c"]
    corr = np.array([[1.0, 0.95, 0.0], [0.95, 1.0, 0.0], [0.0, 0.0, 1.0]])
    cov = _cov(corr, [0.1, 0.1, 0.1], names)
    w = hierarchical_risk_parity(cov)
    assert w["c"] > w["a"] and w["c"] > w["b"]  # the diversifier gets more than each redundant
