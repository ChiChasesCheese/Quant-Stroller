"""Regression tests for bugs found by the adversarial multi-agent review of the session's work.

Each test reproduces a concrete crash / wrong-output that a reviewer demonstrated by running
code, and pins the hardened behaviour so it cannot regress.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.experiment.stats import breakeven_sharpe
from quant.portfolio.factor_risk import factor_exposures


def test_breakeven_sharpe_returns_inf_instead_of_crashing_on_tiny_sample() -> None:
    # n_obs=2 makes PSR saturate below min_prob for any Sharpe -> brentq cannot bracket.
    # Expected: inf ("no Sharpe clears the gate at this sample"), not an uncaught ValueError.
    assert breakeven_sharpe(1, 2) == float("inf")
    assert breakeven_sharpe(100, 3) == float("inf") or math.isfinite(breakeven_sharpe(100, 3))


def test_factor_exposures_r_squared_stays_in_unit_interval_for_constant_returns() -> None:
    # A constant return stream has undefined R^2; float noise in lstsq used to drive it to -5.0.
    idx = pd.date_range("2020-01-01", periods=60, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    returns = pd.Series(0.01, index=idx)  # constant, but float rounding leaves ss_tot ~ 1e-35
    factors = pd.DataFrame({"mkt": rng.normal(0, 0.01, 60)}, index=idx)
    fe = factor_exposures(returns, factors)
    assert 0.0 <= fe.r_squared <= 1.0
