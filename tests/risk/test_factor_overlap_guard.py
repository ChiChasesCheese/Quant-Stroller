"""Regression: factor-model fits must reject overlapping asset/factor names with a clear error.

Using a tradable as its own factor (e.g. SPY as both an asset and the market factor) is a
degenerate setup — the asset regressed on itself fits perfectly with zero residual. Previously
this crashed deep in pandas with a cryptic "Shape of passed values" error; now it raises a clear
ValueError naming the shared columns.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.covariance import factor_model_covariance
from quant.portfolio.factor_risk import fit_factor_risk_model


def _data() -> tuple[pd.DataFrame, pd.DataFrame]:
    idx = pd.date_range("2020-01-01", periods=80, freq="D")
    rng = np.random.default_rng(0)
    assets = pd.DataFrame(rng.normal(size=(80, 2)), index=idx, columns=["SPY", "AAPL"])
    factors = pd.DataFrame(rng.normal(size=(80, 1)), index=idx, columns=["SPY"])  # shares "SPY"
    return assets, factors


def test_factor_model_covariance_rejects_shared_names() -> None:
    a, f = _data()
    with pytest.raises(ValueError, match="SPY"):
        factor_model_covariance(a, f)


def test_fit_factor_risk_model_rejects_shared_names() -> None:
    a, f = _data()
    with pytest.raises(ValueError, match="SPY"):
        fit_factor_risk_model(a, f)


def test_disjoint_names_still_work() -> None:
    idx = pd.date_range("2020-01-01", periods=80, freq="D")
    rng = np.random.default_rng(1)
    a = pd.DataFrame(rng.normal(size=(80, 2)), index=idx, columns=["AAPL", "MSFT"])
    f = pd.DataFrame(rng.normal(size=(80, 1)), index=idx, columns=["MKT"])
    cov = factor_model_covariance(a, f)
    assert cov.shape == (2, 2)
