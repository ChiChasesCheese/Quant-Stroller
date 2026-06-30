"""Tests-as-spec for the bounded-regression alpha blend (bounded_max_sharpe).

Kakushadze's 'combining alphas via bounded regression': the unconstrained max-Sharpe
combination w ∝ Σ⁻¹μ is unstable/concentrated over many alphas, so bound each alpha's
weight and (by default) keep only the long side — each alpha is a standalone positive edge.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import bounded_max_sharpe


def _cov(diag: list[float], names: list[str]) -> pd.DataFrame:
    return pd.DataFrame(np.diag(diag), index=names, columns=names)


def test_equal_uncorrelated_alphas_get_equal_weight() -> None:
    names = ["a", "b", "c"]
    mu = pd.Series([0.001, 0.001, 0.001], index=names)
    cov = _cov([1e-4, 1e-4, 1e-4], names)
    w = bounded_max_sharpe(mu, cov)
    assert np.allclose(w.to_numpy(), 1 / 3, atol=1e-9)
    assert abs(w.sum() - 1.0) < 1e-9


def test_bounded_max_sharpe_respects_the_weight_cap() -> None:
    names = ["star", "b", "c"]
    mu = pd.Series([0.01, 0.001, 0.001], index=names)  # one alpha would dominate
    cov = _cov([1e-4, 1e-4, 1e-4], names)
    w = bounded_max_sharpe(mu, cov, max_weight=0.5)
    assert w["star"] <= 0.5 + 1e-9  # capped
    assert abs(w.sum() - 1.0) < 1e-9  # still fully invested across alphas


def test_long_only_floors_a_negative_alpha() -> None:
    names = ["good", "bad", "ok"]
    mu = pd.Series([0.01, -0.005, 0.003], index=names)
    cov = _cov([1e-4, 1e-4, 1e-4], names)
    w_long = bounded_max_sharpe(mu, cov, long_only=True)
    assert w_long["bad"] == 0.0  # a negative-mean alpha is dropped, not shorted
    assert (w_long >= -1e-12).all()
    # with long_only off, the L/S tangency can take the short side
    w_ls = bounded_max_sharpe(mu, cov, long_only=False, max_weight=1.0)
    assert w_ls["bad"] < 0.0


def test_singular_covariance_does_not_crash() -> None:
    # perfectly redundant alphas -> singular covariance (exactly when raw mean-variance blows
    # up; the whole reason to pair with shrinkage). bounded_max_sharpe must degrade, not crash.
    names = ["a", "b"]
    cov = pd.DataFrame([[1e-4, 1e-4], [1e-4, 1e-4]], index=names, columns=names)
    w = bounded_max_sharpe(pd.Series([0.001, 0.001], index=names), cov)
    assert np.isfinite(w.to_numpy()).all()
    assert abs(w.sum() - 1.0) < 1e-9


def test_long_short_cap_preserves_short_sign_and_magnitude() -> None:
    # with long_only=False a binding cap must bound |weight| while keeping the short leg short,
    # not redistribute the cap excess into the negative weight and destroy it
    names = ["a", "b", "c"]
    mu = pd.Series([0.02, -0.01, 0.003], index=names)  # b is a clear short
    cov = _cov([1e-4, 1e-4, 1e-4], names)
    w = bounded_max_sharpe(mu, cov, long_only=False, max_weight=0.5)
    assert w["b"] < 0.0  # the short leg stays short
    assert (w.abs() <= 0.5 + 1e-9).all()  # cap binds on magnitude
    assert abs(w.abs().sum() - 1.0) < 1e-9  # still gross-1 normalized


def test_tilts_toward_the_higher_sharpe_alpha() -> None:
    names = ["a", "b"]
    mu = pd.Series([0.002, 0.001], index=names)  # a has twice the mean, same vol
    cov = _cov([1e-4, 1e-4], names)
    w = bounded_max_sharpe(mu, cov)
    assert w["a"] > w["b"]
