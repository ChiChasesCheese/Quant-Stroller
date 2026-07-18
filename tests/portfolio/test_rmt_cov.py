"""RMT / Marchenko-Pastur covariance cleaning — risk hygiene, not alpha (qs-bc9)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.covariance import mp_edges, rmt_denoise_cov, sample_cov
from quant.risk.factor_model import FactorModel


def test_mp_edges_match_classic_formula() -> None:
    # q = N/T = 0.25 → λ± = (1 ± 0.5)²
    lam_min, lam_max = mp_edges(n_obs=200, n_vars=50)
    assert lam_min == pytest.approx(0.25)
    assert lam_max == pytest.approx(2.25)


def _spiked_returns(
    n_obs: int = 500, n_vars: int = 50, n_spikes: int = 2, seed: int = 0
) -> pd.DataFrame:
    """Strong-factor panel so sample corr has clear spikes above the MP edge."""
    rng = np.random.default_rng(seed)
    f = rng.normal(0.0, 1.0, (n_obs, n_spikes))
    loadings = np.zeros((n_vars, n_spikes))
    # disjoint blocks load hard on each factor
    block = n_vars // n_spikes
    for k in range(n_spikes):
        loadings[k * block : (k + 1) * block, k] = 2.5
    noise = rng.normal(0.0, 1.0, (n_obs, n_vars))
    x = f @ loadings.T + noise
    x = (x - x.mean(0)) / x.std(0, ddof=1)
    return pd.DataFrame(x, columns=[f"a{i}" for i in range(n_vars)])


def test_rmt_denoise_flattens_bulk_keeps_spikes() -> None:
    """Synthetic spiked correlation: eigenvalues inside MP bulk tighten; spikes remain."""
    n_obs, n_vars = 500, 50
    returns = _spiked_returns(n_obs=n_obs, n_vars=n_vars)
    cov = sample_cov(returns)
    # work on correlation spectrum (unit variances)
    corr = returns.corr()
    raw_evals = np.sort(np.linalg.eigvalsh(corr.to_numpy()))[::-1]
    _, lam_max = mp_edges(n_obs=n_obs, n_vars=n_vars)

    cleaned = rmt_denoise_cov(cov, n_obs=n_obs)
    # cleaned cov has original variances; compare correlation spectra
    std = np.sqrt(np.clip(np.diag(cleaned.to_numpy()), 1e-18, None))
    clean_corr = cleaned.to_numpy() / np.outer(std, std)
    clean_evals = np.sort(np.linalg.eigvalsh(clean_corr))[::-1]

    n_spikes_raw = int(np.sum(raw_evals > lam_max))
    assert n_spikes_raw >= 2
    # spikes stay above the classical MP edge
    assert clean_evals[0] > lam_max
    assert clean_evals[1] > lam_max
    # bulk tighter after cleaning
    raw_bulk = raw_evals[n_spikes_raw:]
    clean_bulk = clean_evals[n_spikes_raw:]
    assert clean_bulk.std() < 0.6 * raw_bulk.std()
    # still PSD + symmetric labelled
    assert np.allclose(cleaned.to_numpy(), cleaned.to_numpy().T)
    assert np.linalg.eigvalsh(cleaned.to_numpy()).min() > -1e-10
    assert list(cleaned.columns) == list(cov.columns)


def test_rmt_denoise_default_off_factor_model_unchanged() -> None:
    """Optional flag: FactorModel.fit default must match pre-rmt factor_cov."""
    rng = np.random.default_rng(1)
    n_names, n_dates = 30, 80
    names = [f"n{i}" for i in range(n_names)]
    dates = pd.date_range("2020-01-01", periods=n_dates, freq="B")
    b = rng.normal(size=(n_names, 1))
    f = rng.normal(scale=0.01, size=(n_dates, 1))
    e = rng.normal(scale=0.02, size=(n_dates, n_names))
    returns = pd.DataFrame(f @ b.T + e, index=dates, columns=names)
    exposures = {"mkt": pd.DataFrame(np.tile(b[:, 0], (n_dates, 1)), index=dates, columns=names)}

    base = FactorModel.fit(returns, exposures)
    flagged_off = FactorModel.fit(returns, exposures, rmt_denoise=False)
    flagged_on = FactorModel.fit(returns, exposures, rmt_denoise=True)

    assert np.allclose(base.factor_cov.to_numpy(), flagged_off.factor_cov.to_numpy())
    # with K=1, RMT is nearly a no-op but the flag must be accepted and return PSD
    assert np.linalg.eigvalsh(flagged_on.factor_cov.to_numpy()).min() > -1e-12


def test_rmt_denoise_rejects_bad_n_obs() -> None:
    cov = pd.DataFrame([[1.0, 0.1], [0.1, 1.0]], index=["a", "b"], columns=["a", "b"])
    with pytest.raises(ValueError, match="n_obs"):
        rmt_denoise_cov(cov, n_obs=1)
