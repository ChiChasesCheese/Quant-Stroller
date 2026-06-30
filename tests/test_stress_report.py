"""Tests-as-spec for the book stress battery (regime breakdown + per-crisis tail risk)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.regime import DEFAULT_REGIMES, stress_report


def _returns() -> pd.Series:
    idx = pd.date_range("2007-01-01", "2023-01-01", freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    vals = rng.normal(0.0003, 0.01, len(idx))
    return pd.Series(vals, index=idx)


def test_stress_report_has_regime_rows_plus_tail_risk_columns() -> None:
    rep = stress_report(_returns())
    assert set(DEFAULT_REGIMES).issubset(rep.index)  # one row per crisis window
    assert "full" in rep.index
    assert {"var", "es", "total_return", "max_drawdown"}.issubset(rep.columns)


def test_stress_report_tail_risk_is_well_formed() -> None:
    rep = stress_report(_returns())
    defined = rep.dropna(subset=["var", "es"])
    assert (defined["var"] > 0.0).all()  # a positive loss magnitude in every covered window
    assert (defined["es"] >= defined["var"] - 1e-12).all()  # ES at least as deep as VaR


def test_stress_report_flags_a_crisis_window() -> None:
    rep = stress_report(_returns())
    assert rep.loc["gfc_2008", "var"] > 0.0  # the 2008 window is covered and has a VaR


def test_stress_report_empty_window_is_nan_not_a_crash() -> None:
    # a regime entirely outside the data -> NaN tail-risk row, no exception
    rep = stress_report(_returns(), regimes={"future": ("2099-01-01", "2099-12-31")})
    assert np.isnan(rep.loc["future", "var"])
    assert rep.loc["full", "var"] > 0.0
