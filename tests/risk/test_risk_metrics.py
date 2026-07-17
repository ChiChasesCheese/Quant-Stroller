"""Tests-as-spec for VaR / expected shortfall — Citadel's pod- and book-level loss metric.

The research brief notes Citadel uses VaR for potential-loss estimation at pod and book
level. These are the historical (non-parametric) estimators, causal when given a window.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.risk_metrics import expected_shortfall, value_at_risk


def _series(vals: np.ndarray) -> pd.Series:
    idx = pd.date_range("2016-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def test_var_matches_the_normal_quantile() -> None:
    r = _series(np.random.default_rng(0).normal(0.0, 0.01, 20000))
    var = value_at_risk(r, level=0.05)
    # 5% historical VaR of N(0, 0.01) ~ 1.645 * sigma, reported as a positive loss
    assert abs(var - 1.645 * 0.01) < 0.001


def test_es_is_deeper_than_var() -> None:
    r = _series(np.random.default_rng(1).normal(0.0005, 0.012, 10000))
    assert expected_shortfall(r, level=0.05) > value_at_risk(r, level=0.05)


def test_var_is_monotone_in_level() -> None:
    r = _series(np.random.default_rng(2).normal(0.0, 0.01, 10000))
    assert value_at_risk(r, level=0.01) > value_at_risk(r, level=0.05)  # deeper tail = bigger loss


def test_rolling_var_is_causal() -> None:
    r = _series(np.random.default_rng(3).normal(0.0, 0.01, 800))
    full = value_at_risk(r, level=0.05, window=126)
    trunc = value_at_risk(r.iloc[:500], level=0.05, window=126)
    shared = full.iloc[:500].dropna().index
    pd.testing.assert_series_equal(full.loc[shared], trunc.loc[shared])


def test_rolling_var_tracks_a_vol_regime_shift() -> None:
    calm = np.random.default_rng(4).normal(0.0, 0.005, 400)
    wild = np.random.default_rng(5).normal(0.0, 0.02, 400)
    r = _series(np.concatenate([calm, wild]))
    var = value_at_risk(r, level=0.05, window=126).dropna()
    # VaR in the wild second half is much larger than in the calm first half
    assert var.iloc[-1] > 3.0 * var.iloc[0]


def test_empty_or_all_nan_input_is_nan_not_a_crash() -> None:
    # a degenerate stream must yield NaN, never raise (VaR already did; ES must match)
    assert np.isnan(value_at_risk(pd.Series([], dtype=float)))
    assert np.isnan(expected_shortfall(pd.Series([], dtype=float)))
    assert np.isnan(value_at_risk(_series(np.array([np.nan, np.nan]))))
    assert np.isnan(expected_shortfall(_series(np.array([np.nan, np.nan]))))


def test_full_sample_var_is_a_scalar_rolling_is_a_series() -> None:
    r = _series(np.random.default_rng(6).normal(0.0, 0.01, 500))
    assert isinstance(value_at_risk(r, level=0.05), float)
    assert isinstance(value_at_risk(r, level=0.05, window=63), pd.Series)
