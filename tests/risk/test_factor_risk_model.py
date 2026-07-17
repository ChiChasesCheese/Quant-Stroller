"""Tests-as-spec for the factor risk model + book-level factor risk attribution.

`factor_model_covariance` gives the structured Sigma for an optimizer; this gives the central-
risk *report*: fit a FactorRiskModel (loadings B, factor covariance, specific variance), then
split a book's variance into per-factor contributions vs idiosyncratic (specific) risk. Answers
"which factors is the book actually betting on, and how much risk is genuine stock selection?"
Distinct from per-position risk_contributions and from the single-series factor_exposures.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.linalg import null_space

from quant.portfolio.covariance import factor_model_covariance
from quant.portfolio.factor_risk import (
    FactorRiskModel,
    factor_risk_decomposition,
    fit_factor_risk_model,
)


def _world(noise: float = 0.01, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(seed)
    t, n, k = 6000, 6, 2
    idx = pd.date_range("2005-01-01", periods=t, freq="B")
    fac = pd.DataFrame(rng.normal(0, 0.02, (t, k)), index=idx, columns=["f0", "f1"])
    loadings = rng.normal(0, 1, (n, k))
    eps = rng.normal(0, noise, (t, n))
    rets = pd.DataFrame(
        fac.to_numpy() @ loadings.T + eps, index=idx, columns=[f"s{i}" for i in range(n)]
    )
    return rets, fac, loadings


def test_fit_returns_a_model_with_the_right_shapes() -> None:
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    assert isinstance(m, FactorRiskModel)
    assert m.loadings.shape == (6, 2)
    assert m.factor_cov.shape == (2, 2)
    assert list(m.specific_var.index) == list(rets.columns)


def test_model_covariance_matches_factor_model_covariance() -> None:
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    assert np.allclose(m.covariance().to_numpy(), factor_model_covariance(rets, fac).to_numpy())


def test_decomposition_total_is_factor_plus_specific() -> None:
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    d = factor_risk_decomposition(w, m)
    assert abs(d.total_variance - (d.factor_variance + d.specific_variance)) < 1e-15
    assert abs(d.factor_fraction - d.factor_variance / d.total_variance) < 1e-12


def test_decomposition_reconciles_with_the_structured_covariance() -> None:
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    cov = m.covariance().to_numpy()
    wv = w.to_numpy()
    assert abs(factor_risk_decomposition(w, m).total_variance - float(wv @ cov @ wv)) < 1e-15


def test_per_factor_contributions_sum_to_factor_variance() -> None:
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    d = factor_risk_decomposition(w, m)
    assert abs(d.factor_contributions.sum() - d.factor_variance) < 1e-15
    assert list(d.factor_contributions.index) == ["f0", "f1"]


def test_factor_neutral_book_is_almost_all_specific_risk() -> None:
    # a book with zero net factor exposure (w in the null space of B') carries no factor risk
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    ns = null_space(m.loadings.to_numpy().T)  # B' w = 0
    w = pd.Series(ns[:, 0], index=rets.columns)
    d = factor_risk_decomposition(w, m)
    assert d.factor_variance < 1e-12
    assert d.factor_fraction < 1e-6  # essentially pure stock selection


def test_factor_fraction_is_in_unit_interval() -> None:
    rets, fac, _ = _world()
    m = fit_factor_risk_model(rets, fac)
    rng = np.random.default_rng(3)
    for _ in range(5):
        w = pd.Series(rng.normal(size=6), index=rets.columns)
        frac = factor_risk_decomposition(w, m).factor_fraction
        assert 0.0 <= frac <= 1.0
