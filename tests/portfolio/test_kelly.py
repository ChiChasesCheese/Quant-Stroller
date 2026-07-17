"""Tests-as-spec for growth-optimal (Kelly) sizing.

The capital-allocation concern's growth-optimal leg: bet the fraction of capital that
maximizes expected log-growth. Scalar f* = mu/sigma^2; multivariate f* = Sigma^-1 mu (the
same direction as the mean-variance tangency, read as *leverage*). Fractional Kelly trades
growth for drawdown control — the famous result that half-Kelly keeps 75% of the growth at
a quarter of the variance. Over-betting (fraction > 1) *lowers* growth: Kelly is the peak.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.kelly import kelly_fraction, kelly_growth_rate, kelly_weights


def test_scalar_fraction_is_mean_over_variance() -> None:
    assert abs(kelly_fraction(0.1, 0.04) - 2.5) < 1e-12


def test_scalar_fraction_zero_on_no_edge_or_degenerate_variance() -> None:
    assert kelly_fraction(0.0, 0.04) == 0.0
    assert kelly_fraction(0.1, 0.0) == 0.0
    assert kelly_fraction(0.1, -1.0) == 0.0


def test_diagonal_cov_reduces_to_per_asset_mean_over_variance() -> None:
    names = ["a", "b"]
    mean = pd.Series([0.1, 0.2], index=names)
    cov = pd.DataFrame(np.diag([0.04, 0.25]), index=names, columns=names)
    w = kelly_weights(mean, cov)
    assert abs(w["a"] - 2.5) < 1e-9 and abs(w["b"] - 0.8) < 1e-9


def test_single_asset_weights_match_the_scalar_formula() -> None:
    mean = pd.Series([0.1], index=["a"])
    cov = pd.DataFrame([[0.04]], index=["a"], columns=["a"])
    assert abs(kelly_weights(mean, cov)["a"] - kelly_fraction(0.1, 0.04)) < 1e-9


def test_fraction_scales_the_weights_linearly() -> None:
    names = ["a", "b"]
    mean = pd.Series([0.1, 0.2], index=names)
    cov = pd.DataFrame(np.diag([0.04, 0.25]), index=names, columns=names)
    full = kelly_weights(mean, cov)
    half = kelly_weights(mean, cov, fraction=0.5)
    assert np.allclose(half.to_numpy(), 0.5 * full.to_numpy())


def test_full_kelly_growth_is_half_the_squared_sharpe() -> None:
    # single asset: g* = mu^2 / (2 sigma^2) = Sharpe^2 / 2
    mean = pd.Series([0.1], index=["a"])
    cov = pd.DataFrame([[0.04]], index=["a"], columns=["a"])
    assert abs(kelly_growth_rate(mean, cov) - 0.125) < 1e-12  # 0.1^2 / (2*0.04)


def test_half_kelly_keeps_three_quarters_of_the_growth() -> None:
    names = ["a", "b"]
    rng = np.random.default_rng(0)
    a = rng.normal(size=(2, 2))
    cov = pd.DataFrame(a @ a.T + np.eye(2), index=names, columns=names)
    mean = pd.Series([0.05, 0.08], index=names)
    full = kelly_growth_rate(mean, cov, fraction=1.0)
    half = kelly_growth_rate(mean, cov, fraction=0.5)
    assert abs(half / full - 0.75) < 1e-9  # the famous fractional-Kelly result


def test_growth_peaks_at_full_kelly() -> None:
    names = ["a", "b"]
    mean = pd.Series([0.05, 0.08], index=names)
    cov = pd.DataFrame(np.diag([0.04, 0.09]), index=names, columns=names)
    g_full = kelly_growth_rate(mean, cov, fraction=1.0)
    assert g_full > kelly_growth_rate(mean, cov, fraction=0.5)  # under-betting
    assert g_full > kelly_growth_rate(mean, cov, fraction=1.5)  # over-betting hurts


def test_singular_covariance_does_not_crash() -> None:
    names = ["a", "b"]
    mean = pd.Series([0.1, 0.1], index=names)
    cov = pd.DataFrame(np.full((2, 2), 0.04), index=names, columns=names)  # rank 1
    w = kelly_weights(mean, cov)
    assert np.isfinite(w.to_numpy()).all()
