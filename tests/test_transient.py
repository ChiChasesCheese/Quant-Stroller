"""Spec for the transient-factor / regime-driver detector (Citadel-PRD F5).

Citadel builds an *orthogonal* factor when a new structural driver emerges and admits it only
if it explains *new* variance out-of-sample. This detector does a lightweight version: take the
F1 residual (specific) returns, find their leading principal component IN-SAMPLE (a candidate
common driver the current factor set misses), and admit it ONLY if that direction explains
materially more variance OUT-OF-SAMPLE than a random direction. The in-sample-fit /
out-of-sample-confirm split is what stops PCA from "discovering" structure in pure noise.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.risk import FactorModel
from quant.risk.transient import propose_transient_factor, residual_returns


def _model_with_optional_extra(seed: int, *, extra: bool):
    rng = np.random.default_rng(seed)
    n_names, n_dates = 40, 800
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2016-01-01", periods=n_dates, freq="B", tz="UTC")
    b = np.column_stack([rng.uniform(0.5, 1.5, n_names), rng.uniform(-1, 1, n_names)])
    f = rng.standard_normal((n_dates, 2)) * np.array([0.01, 0.007])
    r = f @ b.T + rng.standard_normal((n_dates, n_names)) * 0.004
    g = None
    if extra:
        g = rng.standard_normal(n_names)
        g = g / np.linalg.norm(g)  # a NEW common driver the model doesn't know about
        h = rng.standard_normal(n_dates) * 0.012
        r = r + np.outer(h, g)
    returns = pd.DataFrame(r, index=dates, columns=names)
    exposures = {
        "f0": pd.DataFrame(np.tile(b[:, 0], (n_dates, 1)), index=dates, columns=names),
        "f1": pd.DataFrame(np.tile(b[:, 1], (n_dates, 1)), index=dates, columns=names),
    }
    fm = FactorModel.fit(returns, exposures)
    return returns, fm, (None if g is None else pd.Series(g, index=names))


def test_residual_returns_are_orthogonal_to_existing_factors() -> None:
    returns, fm, _ = _model_with_optional_extra(0, extra=True)
    resid = residual_returns(returns, fm)
    # residuals carry ~no net exposure to the model's own factors, per date.
    for f in fm.factor_names:
        dot = (resid * fm.exposures[f]).sum(axis=1)
        assert np.allclose(dot.dropna().to_numpy(), 0.0, atol=1e-6)


def test_detects_a_planted_transient_factor() -> None:
    returns, fm, g = _model_with_optional_extra(1, extra=True)
    tf = propose_transient_factor(returns, fm, name="regime")
    assert tf is not None
    # recovered loadings align with the planted driver (sign-free).
    cos = abs(
        float(
            np.dot(tf.loadings.reindex(g.index), g)
            / (np.linalg.norm(tf.loadings) * np.linalg.norm(g))
        )
    )
    assert cos > 0.8
    assert tf.oos_explained > tf.baseline
    assert tf.name == "regime"


def test_no_false_positive_on_pure_noise() -> None:
    returns, fm, _ = _model_with_optional_extra(2, extra=False)
    tf = propose_transient_factor(returns, fm)
    assert tf is None  # in-sample PCA finds a direction, but it doesn't hold up out-of-sample


def test_proposed_factor_feeds_the_risk_model() -> None:
    returns, fm, _ = _model_with_optional_extra(3, extra=True)
    tf = propose_transient_factor(returns, fm)
    assert tf is not None
    assert tf.exposures.shape == returns.shape
    # adding it as another exposure panel refits cleanly.
    fm2 = FactorModel.fit(returns, {**dict(fm.exposures), "regime": tf.exposures})
    assert "regime" in fm2.factor_names
    assert np.isfinite(fm2.factor_cov.to_numpy()).all()
