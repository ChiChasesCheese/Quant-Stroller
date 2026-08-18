"""Regression tests for the second adversarial multi-agent review (the newest math features).

Each reproduces a concrete defect a reviewer demonstrated by running code, and pins the fix.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.factor_risk import FactorRiskModel, factor_risk_decomposition


def test_factor_risk_model_aligns_fields_by_label_not_position() -> None:
    # specific_var and factor_cov in a DIFFERENT order than the loadings must still attribute
    # each name/factor correctly (the docstring promises label alignment).
    loadings = pd.DataFrame({"F1": [1.0, 0.0, 0.5]}, index=["A", "B", "C"])
    fcov = pd.DataFrame([[0.04]], index=["F1"], columns=["F1"])
    spec = pd.Series([100.0, 2.0, 3.0], index=["C", "B", "A"])  # A=3, B=2, C=100 by label
    m = FactorRiskModel(loadings, fcov, spec)
    d = factor_risk_decomposition(pd.Series([1.0, 0.0, 0.0], index=["A", "B", "C"]), m)
    assert abs(d.specific_variance - 3.0) < 1e-9  # A's specific var, not C's
    # covariance() diagonal must carry A=3, B=2, C=100 specific risk (plus factor part)
    diag = np.diag(m.covariance().to_numpy())
    assert abs(diag[0] - (1.0**2 * 0.04 + 3.0)) < 1e-9  # A: loading^2*fcov + spec
    assert abs(diag[1] - 2.0) < 1e-9
    assert abs(diag[2] - (0.5**2 * 0.04 + 100.0)) < 1e-9


def test_factor_contributions_use_the_loading_factor_order() -> None:
    loadings = pd.DataFrame({"F1": [1.0, 0.0], "F2": [0.0, 1.0]}, index=["A", "B"])
    fcov = pd.DataFrame([[100.0, 0.0], [0.0, 1.0]], index=["F2", "F1"], columns=["F2", "F1"])
    m = FactorRiskModel(loadings, fcov, pd.Series([0.0, 0.0], index=["A", "B"]))
    d = factor_risk_decomposition(pd.Series([1.0, 0.0], index=["A", "B"]), m)
    assert abs(d.factor_variance - 1.0) < 1e-9  # exposure is to F1 (var 1), not F2 (var 100)
    assert abs(d.factor_contributions["F1"] - 1.0) < 1e-9
