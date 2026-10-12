"""Correctness proofs for the qs-i14g RMT-denoising spike (`research/scout_labs/rmt_denoise`).

**Every number in this file is synthetic.** Nothing here measures an edge, a Sharpe or an
IC, and nothing here is a verdict on the idea: the spike has no judgeable data in this
container (fornax raw zone unreachable). These tests prove the *code computes what the
closed forms say it computes* — MP moments, trace preservation, PSD, exact recovery of a
planted factor, and no look-ahead — which is exactly the part that must be right before
real data is ever pointed at it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy import integrate

from research.scout_labs.rmt_denoise.rmt import (
    denoise_correlation,
    denoise_covariance,
    fit_bulk_variance,
    mp_bulk_edges,
    mp_density,
)

# ------------------------------------------------------------------ closed forms


@pytest.mark.parametrize("q", [0.05, 0.2, 0.5, 0.9])
def test_mp_density_integrates_to_one_closed_form(q: float) -> None:
    """Known answer: the MP bulk carries all the mass when q <= 1."""
    lo, hi = mp_bulk_edges(q)
    mass, _ = integrate.quad(lambda x: float(mp_density(x, q)[0]), lo, hi, limit=400)
    assert mass == pytest.approx(1.0, abs=2e-3)


@pytest.mark.parametrize("q", [0.1, 0.4, 0.8])
@pytest.mark.parametrize("sigma2", [1.0, 2.5])
def test_mp_density_moments_match_closed_form(q: float, sigma2: float) -> None:
    """Known answer: mean = sigma2, variance = q * sigma2**2."""
    lo, hi = mp_bulk_edges(q, sigma2)

    def moment(k: int) -> float:
        val, _ = integrate.quad(
            lambda x: x**k * float(mp_density(x, q, sigma2)[0]), lo, hi, limit=400
        )
        return float(val)

    mean = moment(1)
    var = moment(2) - mean**2
    assert mean == pytest.approx(sigma2, rel=2e-3)
    assert var == pytest.approx(q * sigma2**2, rel=5e-3)


def test_mp_bulk_edges_reject_bad_input() -> None:
    with pytest.raises(ValueError, match="q must be positive"):
        mp_bulk_edges(0.0)
    with pytest.raises(ValueError, match="sigma2 must be positive"):
        mp_bulk_edges(0.5, -1.0)


def test_mp_density_is_zero_outside_the_bulk() -> None:
    lo, hi = mp_bulk_edges(0.25)
    xs = np.array([lo - 0.1, lo, hi, hi + 0.1])
    assert np.allclose(mp_density(xs, 0.25), 0.0)


# ------------------------------------------------------------------ spectrum of pure noise


def test_pure_noise_spectrum_sits_inside_the_mp_bulk_synthetic_only() -> None:
    """Synthetic iid Gaussian panel: sample eigenvalues must land in [l_minus, l_plus].

    This is the null the estimator is built on. A tiny tolerance absorbs the O(N^-2/3)
    Tracy-Widom fluctuation of the largest eigenvalue.
    """
    rng = np.random.default_rng(20260830)
    n_assets, obs = 100, 500
    panel = rng.standard_normal((obs, n_assets))
    corr = np.corrcoef(panel, rowvar=False)
    vals = np.linalg.eigvalsh(corr)
    lo, hi = mp_bulk_edges(n_assets / obs)
    assert vals.max() < hi * 1.06
    assert vals.min() > lo * 0.55  # small edge is the soft one; the upper edge is the gate


def test_denoising_pure_noise_collapses_to_near_identity_synthetic_only() -> None:
    """Synthetic iid panel has population correlation = I; denoising must recover it."""
    rng = np.random.default_rng(11)
    n_assets, obs = 80, 400
    panel = rng.standard_normal((obs, n_assets))
    corr = np.corrcoef(panel, rowvar=False)
    denoised, spectrum = denoise_correlation(corr, n_assets / obs)

    identity = np.eye(n_assets)
    err_sample = np.linalg.norm(corr - identity)
    err_denoised = np.linalg.norm(denoised - identity)
    assert err_denoised < 0.05 * err_sample
    assert spectrum.n_signal == 0


# ------------------------------------------------------------------ structural invariants


def _one_factor_panel(
    rng: np.random.Generator, n_assets: int, obs: int, beta: np.ndarray, idio: float
) -> tuple[np.ndarray, np.ndarray]:
    """Synthetic one-factor returns plus the *population* covariance they were drawn from."""
    factor = rng.standard_normal(obs)
    noise = rng.standard_normal((obs, n_assets)) * idio
    panel = np.outer(factor, beta) + noise
    population = np.outer(beta, beta) + np.eye(n_assets) * idio**2
    return panel, population


def test_clipping_preserves_trace_and_is_psd_synthetic_only() -> None:
    rng = np.random.default_rng(3)
    n_assets, obs = 60, 200
    beta = rng.uniform(0.4, 1.2, n_assets)
    panel, _ = _one_factor_panel(rng, n_assets, obs, beta, idio=0.8)
    corr = np.corrcoef(panel, rowvar=False)
    denoised, spectrum = denoise_correlation(corr, n_assets / obs)

    # trace is preserved by clipping-to-the-average, and by the unit-diagonal rescale
    assert spectrum.denoised_eigenvalues.sum() == pytest.approx(spectrum.eigenvalues.sum())
    assert np.trace(denoised) == pytest.approx(n_assets)
    assert np.allclose(np.diag(denoised), 1.0)
    assert np.linalg.eigvalsh(denoised).min() > 0.0
    assert np.allclose(denoised, denoised.T)


def test_signal_eigenpair_survives_denoising_synthetic_only() -> None:
    """The planted factor must be left alone: same eigenvalue, same direction."""
    rng = np.random.default_rng(5)
    n_assets, obs = 60, 300
    beta = rng.uniform(0.6, 1.0, n_assets)
    panel, _ = _one_factor_panel(rng, n_assets, obs, beta, idio=0.7)
    corr = np.corrcoef(panel, rowvar=False)
    denoised, spectrum = denoise_correlation(corr, n_assets / obs)

    assert spectrum.n_signal >= 1
    assert spectrum.denoised_eigenvalues[0] == pytest.approx(spectrum.eigenvalues[0])
    top_sample = np.linalg.eigh(corr)[1][:, -1]
    top_denoised = np.linalg.eigh(denoised)[1][:, -1]
    cosine = abs(float(top_sample @ top_denoised))
    assert cosine > 0.999


def test_residual_rule_leaks_eigenvalues_just_above_one_synthetic_only() -> None:
    """Characterises a KNOWN weakness of Laloux's residual fit — documented, not hidden.

    A single dominant market factor takes so much trace mass out of the bulk that the
    fitted ``sigma2`` (and therefore the bulk edge) falls well below 1. Eigenvalues sitting
    just above 1 — pure noise on any reading — then land outside the shrunken bulk and are
    kept. The consequence is a mildly over-parameterised "signal" set, never a lost factor,
    which is the safe direction; but a caller who reads ``n_signal`` as "the number of real
    factors" would be wrong, so the behaviour is pinned here.
    """
    rng = np.random.default_rng(5)
    n_assets, obs = 60, 300
    beta = rng.uniform(0.6, 1.0, n_assets)
    panel, _ = _one_factor_panel(rng, n_assets, obs, beta, idio=0.7)
    _, spectrum = denoise_correlation(np.corrcoef(panel, rowvar=False), n_assets / obs)

    assert spectrum.n_signal > 1  # only one factor was planted
    assert spectrum.bulk_edge < 1.0  # ... because the fitted edge dropped below unity
    assert spectrum.eigenvalues[1] < 1.05  # the leaked eigenvalue is indistinguishable noise


def test_denoised_correlation_is_closer_to_the_known_population_synthetic_only() -> None:
    """Known-answer check against the population matrix the panel was generated from.

    This is a statement about the estimator on data whose truth we wrote down ourselves —
    NOT a claim that RMT denoising helps on markets. That claim needs real returns and a
    pre-registered decision rule (see the spike README).

    The comparison is made in **correlation space**, which is where the estimator makes its
    claim; marginal volatilities are passed through untouched, so a covariance-space norm
    would mostly measure sampling error in the vols, which RMT says nothing about.
    """
    n_assets, obs = 100, 260
    wins = 0
    for seed in range(10):
        rng = np.random.default_rng(seed)
        beta = rng.uniform(0.5, 1.1, n_assets)
        panel, population = _one_factor_panel(rng, n_assets, obs, beta, idio=0.9)
        scale = np.sqrt(np.diag(population))
        population_corr = population / np.outer(scale, scale)

        sample_corr = np.corrcoef(panel, rowvar=False)
        denoised, _ = denoise_correlation(sample_corr, n_assets / obs)
        err_sample = np.linalg.norm(sample_corr - population_corr)
        err_denoised = np.linalg.norm(denoised - population_corr)
        wins += int(err_denoised < err_sample)
    assert wins == 10  # every seed, not a cherry-picked one


def test_denoise_covariance_keeps_marginal_variances_exactly() -> None:
    rng = np.random.default_rng(9)
    frame = pd.DataFrame(
        rng.standard_normal((150, 20)) * rng.uniform(0.5, 3.0, 20),
        columns=[f"A{i}" for i in range(20)],
    )
    denoised, _ = denoise_covariance(frame)
    assert np.allclose(np.diag(denoised.to_numpy()), frame.var(ddof=1).to_numpy())
    assert list(denoised.columns) == list(frame.columns)


def test_denoising_commutes_with_asset_permutation_synthetic_only() -> None:
    """Relabelling assets must not change the answer (no hidden order dependence)."""
    rng = np.random.default_rng(13)
    n_assets, obs = 40, 200
    beta = rng.uniform(0.5, 1.0, n_assets)
    panel, _ = _one_factor_panel(rng, n_assets, obs, beta, idio=0.8)
    frame = pd.DataFrame(panel, columns=[f"A{i}" for i in range(n_assets)])
    perm = list(rng.permutation(frame.columns))

    direct, _ = denoise_covariance(frame)
    permuted, _ = denoise_covariance(frame[perm])
    assert np.allclose(direct.loc[perm, perm].to_numpy(), permuted.to_numpy(), atol=1e-10)


def test_denoise_uses_only_the_rows_it_is_given_no_lookahead() -> None:
    """Causality of the transform itself: appending future rows cannot change the past."""
    rng = np.random.default_rng(17)
    frame = pd.DataFrame(rng.standard_normal((300, 25)), columns=[f"A{i}" for i in range(25)])
    early, _ = denoise_covariance(frame.iloc[:150])
    future = pd.concat([frame.iloc[:150], frame.iloc[150:] * 50.0], axis=0)
    early_again, _ = denoise_covariance(future.iloc[:150])
    assert np.allclose(early.to_numpy(), early_again.to_numpy())


# ------------------------------------------------------------------ degenerate inputs


def test_fit_bulk_variance_is_a_fixed_point_synthetic_only() -> None:
    rng = np.random.default_rng(19)
    n_assets, obs = 50, 250
    beta = rng.uniform(0.6, 1.0, n_assets)
    panel, _ = _one_factor_panel(rng, n_assets, obs, beta, idio=0.8)
    vals = np.linalg.eigvalsh(np.corrcoef(panel, rowvar=False))[::-1]
    sigma2, k = fit_bulk_variance(vals, n_assets / obs)
    _, hi = mp_bulk_edges(n_assets / obs, sigma2)
    assert int(np.sum(vals > hi)) == k  # the count that produced sigma2 is the count it implies
    assert 0.0 < sigma2 < 1.0  # signal eigenvalues have taken mass out of the bulk


def test_denoise_correlation_rejects_bad_matrices() -> None:
    with pytest.raises(ValueError, match="square"):
        denoise_correlation(np.zeros((3, 4)), 0.5)
    with pytest.raises(ValueError, match="at least 2 assets"):
        denoise_correlation(np.ones((1, 1)), 0.5)
    asym = np.array([[1.0, 0.3], [0.9, 1.0]])
    with pytest.raises(ValueError, match="symmetric"):
        denoise_correlation(asym, 0.5)


def test_denoise_covariance_rejects_nan_and_constant_columns() -> None:
    frame = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [1.0, np.nan, 2.0]})
    with pytest.raises(ValueError, match="NaN"):
        denoise_covariance(frame)
    flat = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [1.0, 1.0, 1.0]})
    with pytest.raises(ValueError, match="constant column"):
        denoise_covariance(flat)
    with pytest.raises(ValueError, match=">= 2 observations"):
        denoise_covariance(pd.DataFrame({"a": [1.0], "b": [2.0]}))


def test_fit_bulk_variance_rejects_empty() -> None:
    with pytest.raises(ValueError, match="empty"):
        fit_bulk_variance(np.array([]), 0.5)
