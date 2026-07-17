"""Adversarial robustness tests for quant.risk — degenerate inputs the property tests miss.

Two real holes found by reading the code:
1. optimize_portfolio inverts the constraint matrix with np.linalg.solve, which raises on a
   COLLINEAR constraint set (e.g. a constant factor exposure that duplicates the dollar-neutral
   ones-column, or a single-sector dummy). It must degrade gracefully, not crash.
2. propose_transient_factor drops rows with ANY NaN; a single all-NaN residual column (a name
   that never had exposure) would wipe every row and silently kill detection. It must ignore
   such a column and still find a real driver.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.risk import FactorModel, optimize_portfolio, propose_transient_factor


def _panels(seed: int, n_names: int = 40, n_dates: int = 800):
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2016-01-01", periods=n_dates, freq="B", tz="UTC")
    b = np.column_stack([rng.uniform(0.5, 1.5, n_names), rng.uniform(-1, 1, n_names)])
    f = rng.standard_normal((n_dates, 2)) * np.array([0.01, 0.007])
    g = rng.standard_normal(n_names)
    g = g / np.linalg.norm(g)
    h = rng.standard_normal(n_dates) * 0.012
    r = f @ b.T + np.outer(h, g) + rng.standard_normal((n_dates, n_names)) * 0.004
    returns = pd.DataFrame(r, index=dates, columns=names)
    return returns, names, dates, b


def test_optimize_survives_collinear_constraints() -> None:
    returns, names, dates, b = _panels(1)
    # a CONSTANT exposure duplicates the dollar-neutral ones-column -> collinear constraint set.
    exposures = {
        "const": pd.DataFrame(1.0, index=dates, columns=names),
        "mom": pd.DataFrame(np.tile(b[:, 0], (len(dates), 1)), index=dates, columns=names),
    }
    fm = FactorModel.fit(returns, exposures)
    alpha = pd.Series(np.random.default_rng(2).standard_normal(len(names)), index=names)
    # must not raise AND must still satisfy the (redundant) neutrality constraints. With a
    # plain np.linalg.solve on the singular C'Σ⁻¹C the outcome was LAPACK-backend-dependent
    # (OpenBLAS raises LinAlgError — caught on Linux CI; macOS Accelerate returned a finite
    # solution), which is why the projection uses minimum-norm lstsq.
    w = optimize_portfolio(alpha, fm, factor_neutral=True, dollar_neutral=True, gross=1.0)
    assert np.isfinite(w.to_numpy()).all()
    assert float(w.abs().sum()) > 0
    assert abs(float(w.sum())) < 1e-6  # dollar-neutral despite the collinear constraint
    assert abs(float((w * fm.exposures["mom"].iloc[-1]).sum())) < 1e-6  # mom-neutral too


def test_transient_ignores_an_all_nan_name() -> None:
    returns, names, dates, b = _panels(3)
    exposures = {
        "f0": pd.DataFrame(np.tile(b[:, 0], (len(dates), 1)), index=dates, columns=names),
        "f1": pd.DataFrame(np.tile(b[:, 1], (len(dates), 1)), index=dates, columns=names),
    }
    # one name never has exposure -> its residual is all-NaN every date.
    exposures["f0"] = exposures["f0"].copy()
    exposures["f1"] = exposures["f1"].copy()
    exposures["f0"].iloc[:, 0] = np.nan
    exposures["f1"].iloc[:, 0] = np.nan
    fm = FactorModel.fit(returns, exposures)
    tf = propose_transient_factor(returns, fm, name="regime")
    # the all-NaN column must not wipe every row; the planted driver is still found.
    assert tf is not None
    assert tf.oos_explained > tf.baseline
