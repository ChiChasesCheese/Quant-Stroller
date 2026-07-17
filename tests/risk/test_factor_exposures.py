"""Tests-as-spec for multi-factor risk decomposition (the central-risk exposure view).

Citadel's central risk tracks each book's exposure to systematic factors (market/size/
momentum/value/quality) and maximizes the *idiosyncratic* residual. factor_exposures is
that decomposition: regress a return stream on a factor panel -> loadings + systematic
fraction (R^2) + idiosyncratic vol.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.factor_risk import FactorExposure, factor_exposures


def _series(vals: np.ndarray) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def test_recovers_known_factor_loadings() -> None:
    rng = np.random.default_rng(0)
    n = 3000
    fa = _series(rng.normal(0, 0.01, n))
    fb = _series(rng.normal(0, 0.01, n))
    y = 1.5 * fa + 0.5 * fb + _series(rng.normal(0, 0.002, n))  # known loadings + small idio
    exp = factor_exposures(y, pd.DataFrame({"A": fa, "B": fb}))
    assert isinstance(exp, FactorExposure)
    assert abs(exp.betas["A"] - 1.5) < 0.05
    assert abs(exp.betas["B"] - 0.5) < 0.05
    assert exp.r_squared > 0.9  # mostly systematic by construction


def test_idiosyncratic_stream_has_zero_exposure() -> None:
    rng = np.random.default_rng(1)
    n = 3000
    fa = _series(rng.normal(0, 0.01, n))
    fb = _series(rng.normal(0, 0.01, n))
    y = _series(rng.normal(0.0005, 0.01, n))  # independent of the factors
    exp = factor_exposures(y, pd.DataFrame({"A": fa, "B": fb}))
    assert abs(exp.betas["A"]) < 0.1 and abs(exp.betas["B"]) < 0.1
    assert exp.r_squared < 0.1  # almost nothing is systematic
    assert abs(exp.idio_vol - exp.total_vol) < 0.1 * exp.total_vol  # ~all risk is idiosyncratic


def test_r_squared_in_unit_interval_and_single_factor_matches_beta() -> None:
    rng = np.random.default_rng(2)
    n = 2000
    f = _series(rng.normal(0, 0.01, n))
    y = 1.2 * f + _series(rng.normal(0, 0.004, n))
    exp = factor_exposures(y, pd.DataFrame({"mkt": f}))
    assert 0.0 <= exp.r_squared <= 1.0
    # single-factor loading equals the full-sample univariate beta = Cov/Var
    aligned = pd.concat([y, f], axis=1).dropna()
    beta = aligned.cov().iloc[0, 1] / aligned.iloc[:, 1].var()
    assert abs(exp.betas["mkt"] - beta) < 1e-9


def test_summary_exposes_the_decomposition() -> None:
    rng = np.random.default_rng(3)
    n = 1000
    f = _series(rng.normal(0, 0.01, n))
    exp = factor_exposures(1.0 * f + _series(rng.normal(0, 0.005, n)), pd.DataFrame({"mkt": f}))
    s = exp.summary()
    assert {"betas", "alpha", "r_squared", "idio_vol", "total_vol"} <= set(s)
