"""Spec for the PIT cross-sectional factor risk model (Citadel-PRD F1, math core).

A factor risk model answers "what is this book betting on, and how much risk does that
carry" by decomposing returns into ``r = B f + e``: exposures ``B`` (names x factors),
factor returns ``f`` (estimated per date by cross-sectional regression), factor covariance
``F = cov(f)``, and specific (idiosyncratic) variance ``D = diag(var(e))``. Portfolio
ex-ante variance is ``w' (B F B' + D) w`` — the split of that into factor vs specific risk
is the whole point (Griffin: "attribution matters as much as the number").

These tests pin the contract against a synthetic DGP with a KNOWN factor covariance and
specific vol, so we can assert the model recovers the truth within sampling tolerance.
Causal alignment (exposures known before the return they explain) is the caller's job — the
math core takes already-aligned panels, consistent with how the repo pushes causality to
signal construction and checks it at the truncation gate.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.risk.factor_model import FactorModel


def _synthetic(seed: int = 0, n_names: int = 200, n_dates: int = 3000):
    """r = b @ f + e with known factor cov and known specific vol per name.

    Returns (returns, exposures, true_fcov, true_specific_var, b_df).

    N is deliberately large (a realistic cross-section). The sample covariance of the
    *estimated* factor returns carries an errors-in-variables bias ~ ``(B'B)^-1 * specific
    var`` that is O(1/N): visible at N=40, negligible for real 200+ name universes — which
    is the regime this model targets. The estimator is consistent in N.
    """
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2010-01-01", periods=n_dates, freq="B", tz="UTC")

    # Two factors with a known covariance (correlated, different vols).
    true_fcov = np.array([[0.010**2, 0.3 * 0.010 * 0.006], [0.3 * 0.010 * 0.006, 0.006**2]])
    chol = np.linalg.cholesky(true_fcov)
    f = rng.standard_normal((n_dates, 2)) @ chol.T  # dates x 2 factor returns

    # Constant-in-time exposures: factor 0 loadings in [0.5, 1.5], factor 1 in [-1, 1].
    b = np.column_stack([rng.uniform(0.5, 1.5, n_names), rng.uniform(-1.0, 1.0, n_names)])
    b_df = pd.DataFrame(b, index=names, columns=["f0", "f1"])

    true_spec_vol = rng.uniform(0.008, 0.015, n_names)  # per-name idiosyncratic vol
    e = rng.standard_normal((n_dates, n_names)) * true_spec_vol  # dates x names

    r = f @ b.T + e  # dates x names
    returns = pd.DataFrame(r, index=dates, columns=names)
    # Exposures panel per factor: constant over time here, shape dates x names.
    exposures = {
        "f0": pd.DataFrame(np.tile(b[:, 0], (n_dates, 1)), index=dates, columns=names),
        "f1": pd.DataFrame(np.tile(b[:, 1], (n_dates, 1)), index=dates, columns=names),
    }
    true_spec_var = pd.Series(true_spec_vol**2, index=names)
    return (
        returns,
        exposures,
        pd.DataFrame(true_fcov, index=["f0", "f1"], columns=["f0", "f1"]),
        true_spec_var,
        b_df,
    )


def test_fit_recovers_factor_covariance() -> None:
    returns, exposures, true_fcov, _, _ = _synthetic()
    fm = FactorModel.fit(returns, exposures)
    # Factor covariance recovered within sampling tolerance (T=3000).
    assert list(fm.factor_cov.index) == ["f0", "f1"]
    est = fm.factor_cov.to_numpy()
    tru = true_fcov.to_numpy()
    # Relative error on each entry within 15%.
    assert np.allclose(est, tru, rtol=0.15, atol=1e-6), f"est={est}\ntru={tru}"


def test_fit_recovers_specific_variance() -> None:
    returns, exposures, _, true_spec_var, _ = _synthetic()
    fm = FactorModel.fit(returns, exposures)
    # Per-name specific variance recovered on average within 20%.
    est = fm.specific_var.reindex(true_spec_var.index)
    ratio = (est / true_spec_var).to_numpy()
    assert np.all(np.isfinite(ratio))
    assert 0.8 < float(np.mean(ratio)) < 1.2


def test_risk_matches_analytic_ex_ante_vol() -> None:
    returns, exposures, true_fcov, true_spec_var, b_df = _synthetic()
    fm = FactorModel.fit(returns, exposures)
    names = list(returns.columns)
    rng = np.random.default_rng(7)
    w = pd.Series(rng.standard_normal(len(names)), index=names)
    w = w / w.abs().sum()  # a real (dollar-scaled) book

    # Analytic truth: sqrt(w' (B F B' + D) w) with the TRUE parameters.
    b = b_df.reindex(names).to_numpy()
    cov = b @ true_fcov.to_numpy() @ b.T + np.diag(true_spec_var.reindex(names).to_numpy())
    analytic = float(np.sqrt(w.to_numpy() @ cov @ w.to_numpy()))

    est = fm.risk(w)
    assert est == pytest.approx(analytic, rel=0.15)


def test_decompose_splits_factor_and_specific() -> None:
    returns, exposures, _, _, _ = _synthetic()
    fm = FactorModel.fit(returns, exposures)
    names = list(returns.columns)
    w = pd.Series(1.0 / len(names), index=names)  # equal-weight long book

    d = fm.decompose(w)
    total_var = fm.risk(w) ** 2
    # factor + specific variance sum to total ex-ante variance.
    assert d["factor_var"] + d["specific_var"] == pytest.approx(total_var, rel=1e-9)
    # per-factor marginal contributions sum to the factor variance.
    assert float(d["by_factor"].sum()) == pytest.approx(d["factor_var"], rel=1e-9)
    # a long book on positive-mean exposures carries real factor risk.
    assert d["factor_var"] > 0


def test_fit_handles_missing_names_per_date() -> None:
    # Names that are NaN on a date (not yet listed / delisted) must be dropped from that
    # date's cross-sectional regression, not crash or poison the fit.
    returns, exposures, true_fcov, _, _ = _synthetic(seed=3)
    returns = returns.copy()
    returns.iloc[:500, 0] = np.nan  # first name missing for the first 500 dates
    fm = FactorModel.fit(returns, exposures)
    assert np.isfinite(fm.factor_cov.to_numpy()).all()
    # still recovers factor cov despite the ragged panel
    assert np.allclose(fm.factor_cov.to_numpy(), true_fcov.to_numpy(), rtol=0.2, atol=1e-6)


def test_risk_is_zero_for_empty_book() -> None:
    returns, exposures, _, _, _ = _synthetic(seed=5)
    fm = FactorModel.fit(returns, exposures)
    w = pd.Series(0.0, index=returns.columns)
    assert fm.risk(w) == pytest.approx(0.0, abs=1e-12)


def test_covariance_reconstructs_and_matches_risk() -> None:
    returns, exposures, _, _, _ = _synthetic(seed=11)
    fm = FactorModel.fit(returns, exposures)
    names = list(returns.columns)
    cov = fm.covariance(names)
    assert list(cov.index) == names and list(cov.columns) == names
    # symmetric.
    assert np.allclose(cov.to_numpy(), cov.to_numpy().T, atol=1e-12)
    # risk(w) is exactly sqrt(w' Σ w) for the same Σ.
    w = pd.Series(np.random.default_rng(1).standard_normal(len(names)), index=names)
    w = w / w.abs().sum()
    quad = float(w.to_numpy() @ cov.to_numpy() @ w.to_numpy())
    assert fm.risk(w) == pytest.approx(np.sqrt(quad), rel=1e-9)


def _hetero_synthetic(seed: int = 0, n_names: int = 150, n_dates: int = 3000):
    """Like _synthetic but with HETEROSKEDASTIC specific vol: half the names are 10x noisier.

    OLS treats every name equally, so the noisy half inflates the factor-return estimation
    error (and thus cov(f_hat)); GLS down-weights them by 1/specific-var.
    """
    rng = np.random.default_rng(seed)
    names = [f"N{i:03d}" for i in range(n_names)]
    dates = pd.date_range("2010-01-01", periods=n_dates, freq="B", tz="UTC")
    true_fcov = np.array([[0.010**2, 0.3 * 0.010 * 0.006], [0.3 * 0.010 * 0.006, 0.006**2]])
    f = rng.standard_normal((n_dates, 2)) @ np.linalg.cholesky(true_fcov).T
    b = np.column_stack([rng.uniform(0.5, 1.5, n_names), rng.uniform(-1, 1, n_names)])
    spec_vol = np.where(np.arange(n_names) < n_names // 2, 0.005, 0.05)  # half are 10x noisier
    e = rng.standard_normal((n_dates, n_names)) * spec_vol
    returns = pd.DataFrame(f @ b.T + e, index=dates, columns=names)
    exposures = {
        "f0": pd.DataFrame(np.tile(b[:, 0], (n_dates, 1)), index=dates, columns=names),
        "f1": pd.DataFrame(np.tile(b[:, 1], (n_dates, 1)), index=dates, columns=names),
    }
    return returns, exposures, pd.DataFrame(true_fcov, index=["f0", "f1"], columns=["f0", "f1"])


def test_fit_rejects_unknown_method() -> None:
    returns, exposures, _, _, _ = _synthetic(seed=15, n_names=20, n_dates=50)
    with pytest.raises(ValueError, match="method must be"):
        FactorModel.fit(returns, exposures, method="wls")  # type: ignore[arg-type]


def test_fit_rejects_empty_exposures() -> None:
    returns, _, _, _, _ = _synthetic(seed=16, n_names=20, n_dates=50)
    with pytest.raises(ValueError, match="need at least one factor"):
        FactorModel.fit(returns, {})


def test_gls_default_is_ols() -> None:
    returns, exposures, _, _, _ = _synthetic(seed=12)
    default = FactorModel.fit(returns, exposures)
    ols = FactorModel.fit(returns, exposures, method="ols")
    pd.testing.assert_frame_equal(default.factor_returns, ols.factor_returns)
    pd.testing.assert_frame_equal(default.factor_cov, ols.factor_cov)


def test_gls_equals_ols_under_homoskedastic() -> None:
    # equal specific variance -> GLS weights are uniform -> GLS == OLS.
    returns, exposures, _, _, _ = _synthetic(seed=13)  # homoskedastic by construction
    ols = FactorModel.fit(returns, exposures, method="ols")
    gls = FactorModel.fit(returns, exposures, method="gls")
    assert np.allclose(gls.factor_cov.to_numpy(), ols.factor_cov.to_numpy(), rtol=0.05, atol=1e-7)


def test_gls_reduces_eiv_bias_under_heteroskedasticity() -> None:
    returns, exposures, true_fcov = _hetero_synthetic(seed=14)
    ols = FactorModel.fit(returns, exposures, method="ols")
    gls = FactorModel.fit(returns, exposures, method="gls")
    tru = true_fcov.to_numpy()
    ols_err = np.linalg.norm(ols.factor_cov.to_numpy() - tru) / np.linalg.norm(tru)
    gls_err = np.linalg.norm(gls.factor_cov.to_numpy() - tru) / np.linalg.norm(tru)
    # GLS down-weights the noisy half -> its factor covariance is closer to the truth.
    assert gls_err < ols_err
