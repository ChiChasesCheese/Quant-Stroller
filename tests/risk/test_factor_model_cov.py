"""Tests-as-spec for the factor-model (structured) covariance — the central-risk backbone.

The Barra/Axioma-style risk matrix: Sigma = B Sigma_F B' + D, a low-rank factor part (loadings
B times the factor covariance) plus a diagonal of asset-specific (idiosyncratic) variance. The
third covariance estimator next to sample_cov and ledoit_wolf_cov, and the structured one
central risk runs: a well-conditioned NxN matrix every optimizer (mean_variance / kelly /
risk_parity) can consume. Verified on data generated from a known factor model.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.covariance import factor_model_covariance, sample_cov


def _factor_data(
    n_assets: int = 6, n_factors: int = 2, t: int = 8000, noise: float = 0.01, seed: int = 0
) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2000-01-01", periods=t, freq="B")
    fac = rng.normal(0.0, 0.02, (t, n_factors))
    loadings = rng.normal(0.0, 1.0, (n_assets, n_factors))
    eps = rng.normal(0.0, noise, (t, n_assets))
    r = fac @ loadings.T + eps
    names = [f"s{i}" for i in range(n_assets)]
    fnames = [f"f{j}" for j in range(n_factors)]
    return (
        pd.DataFrame(r, index=idx, columns=names),
        pd.DataFrame(fac, index=idx, columns=fnames),
        loadings,
    )


def test_is_square_symmetric_and_labelled() -> None:
    a, f, _ = _factor_data()
    cov = factor_model_covariance(a, f)
    assert list(cov.index) == list(a.columns) == list(cov.columns)
    assert np.allclose(cov.to_numpy(), cov.to_numpy().T)


def test_is_positive_semidefinite() -> None:
    a, f, _ = _factor_data()
    cov = factor_model_covariance(a, f)
    assert np.linalg.eigvalsh(cov.to_numpy()).min() > -1e-12


def test_matches_the_sample_cov_on_a_well_specified_model() -> None:
    # data is genuinely a factor model -> the structured estimate should track the sample cov
    a, f, _ = _factor_data(t=12000)
    fm = factor_model_covariance(a, f).to_numpy()
    sm = sample_cov(a).to_numpy()
    assert np.max(np.abs(fm - sm)) < 5e-5


def test_zero_noise_collapses_to_the_low_rank_factor_part() -> None:
    a, f, _ = _factor_data(noise=0.0, n_factors=2, n_assets=6)
    cov = factor_model_covariance(a, f).to_numpy()
    # with no specific risk the covariance has rank <= n_factors
    evals = np.linalg.eigvalsh(cov)
    assert np.sum(evals > 1e-10) <= 2
    assert np.max(np.abs(cov - sample_cov(a).to_numpy())) < 1e-8


def test_specific_risk_is_diagonal_only() -> None:
    # adding idiosyncratic noise to ONE asset raises its own variance but not its covariances
    a, f, _ = _factor_data(noise=0.005, seed=1)
    base = factor_model_covariance(a, f)
    a2 = a.copy()
    a2["s0"] = a2["s0"] + np.random.default_rng(2).normal(0.0, 0.03, len(a2))
    bumped = factor_model_covariance(a2, f)
    assert bumped.loc["s0", "s0"] > base.loc["s0", "s0"] + 1e-5  # own variance rises
    others = [c for c in a.columns if c != "s0"]
    # covariances of s0 with the rest are driven by factor loadings, ~unchanged by its own noise
    assert (
        np.max(np.abs(bumped.loc["s0", others].to_numpy() - base.loc["s0", others].to_numpy()))
        < 5e-4
    )


def test_single_factor_model_works() -> None:
    a, f, _ = _factor_data(n_factors=1)
    cov = factor_model_covariance(a, f)
    assert cov.shape == (6, 6)
    assert np.linalg.eigvalsh(cov.to_numpy()).min() > -1e-12
