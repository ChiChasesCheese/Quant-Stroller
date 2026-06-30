"""Regression tests for bugs found by the adversarial multi-agent review of the session's work.

Each test reproduces a concrete crash / wrong-output that a reviewer demonstrated by running
code, and pins the hardened behaviour so it cannot regress.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.experiment.stats import breakeven_sharpe
from quant.portfolio.construction import _cluster_var, hierarchical_risk_parity
from quant.portfolio.factor_risk import factor_exposures


def test_breakeven_sharpe_returns_inf_instead_of_crashing_on_tiny_sample() -> None:
    # n_obs=2 makes PSR saturate below min_prob for any Sharpe -> brentq cannot bracket.
    # Expected: inf ("no Sharpe clears the gate at this sample"), not an uncaught ValueError.
    assert breakeven_sharpe(1, 2) == float("inf")
    assert breakeven_sharpe(100, 3) == float("inf") or math.isfinite(breakeven_sharpe(100, 3))


def test_hrp_survives_a_zero_variance_asset() -> None:
    # HRP's docstring promises stability on singular inputs; a halted/constant name (zero
    # variance) must not crash the correlation / inverse-variance steps.
    cols = ["A", "B", "C"]
    cov = pd.DataFrame(
        [[0.04, 0.01, 0.0], [0.01, 0.09, 0.0], [0.0, 0.0, 0.0]], index=cols, columns=cols
    )
    w = hierarchical_risk_parity(cov)
    assert np.isfinite(w.to_numpy()).all()
    assert abs(w.sum() - 1.0) < 1e-9  # still a valid, fully-invested book
    assert w["C"] == 0.0  # the degenerate (riskless/halted) name is dropped to zero weight


def test_cluster_var_is_finite_with_a_zero_variance_name() -> None:
    cov = pd.DataFrame([[0.04, 0.0], [0.0, 0.0]], index=["A", "B"], columns=["A", "B"])
    v = _cluster_var(cov, ["A", "B"])
    assert math.isfinite(v) and v >= 0.0


def test_factor_exposures_r_squared_stays_in_unit_interval_for_constant_returns() -> None:
    # A constant return stream has undefined R^2; float noise in lstsq used to drive it to -5.0.
    idx = pd.date_range("2020-01-01", periods=60, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    returns = pd.Series(0.01, index=idx)  # constant, but float rounding leaves ss_tot ~ 1e-35
    factors = pd.DataFrame({"mkt": rng.normal(0, 0.01, 60)}, index=idx)
    fe = factor_exposures(returns, factors)
    assert 0.0 <= fe.r_squared <= 1.0
