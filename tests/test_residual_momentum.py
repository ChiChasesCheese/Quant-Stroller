"""Tests for ResidualMomentum (Blitz-Huij-Martens residual momentum), PIT variant.

No network: all fixtures are synthetic close panels. Covers construction
validation, the equal-weight market proxy, residual math (beta is actually
stripped), the weight-frame contract, NaN / mid-series-exit tolerance, and the
no-look-ahead truncation-invariance property.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.residual_momentum import (
    ResidualMomentum,
    equal_weight_market_return,
    residual_panel,
)


def _panel(n: int = 800, seed: int = 0) -> pd.DataFrame:
    """Synthetic close panel: 6 stocks with mixed beta on a latent market + idio."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-04", periods=n, freq="B", tz="UTC")
    r_m = rng.normal(0.0003, 0.01, n)
    cols = {}
    for i, beta in enumerate([0.5, 1.0, 1.3, 1.6, 0.8, 1.1]):
        idio = rng.normal(0.0, 0.012, n)
        cols[f"S{i}"] = beta * r_m + idio
    return pd.DataFrame(
        {c: (1.0 + pd.Series(ret, index=idx)).cumprod() * 100.0 for c, ret in cols.items()}
    )


def test_construction_validation() -> None:
    ResidualMomentum()  # defaults OK
    with pytest.raises(ValueError):
        ResidualMomentum(top_frac=0.0)
    with pytest.raises(ValueError):
        ResidualMomentum(top_frac=1.5)
    with pytest.raises(ValueError):
        ResidualMomentum(formation=20, skip=21)
    with pytest.raises(ValueError):
        ResidualMomentum(reg_window=10)


def test_equal_weight_market_return() -> None:
    idx = pd.date_range("2020-01-01", periods=4, freq="B", tz="UTC")
    close = pd.DataFrame({"A": [10.0, 11.0, 11.0, 12.0], "B": [20.0, 20.0, 22.0, 22.0]}, index=idx)
    mkt = equal_weight_market_return(close)
    # day2: A +10%, B 0% -> mean 5%; day3: A 0%, B +10% -> 5%
    assert mkt.iloc[0] != mkt.iloc[0] or pd.isna(mkt.iloc[0])  # first is NaN
    assert abs(mkt.iloc[1] - 0.05) < 1e-12
    assert abs(mkt.iloc[2] - 0.05) < 1e-12


def test_equal_weight_market_skips_nan() -> None:
    idx = pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC")
    close = pd.DataFrame({"A": [10.0, 12.0, 12.0], "B": [np.nan, np.nan, 20.0]}, index=idx)
    mkt = equal_weight_market_return(close)
    # day2 only A has a return (+20%); B not listed -> mean over the single name
    assert abs(mkt.iloc[1] - 0.2) < 1e-12


def test_residual_panel_shape_keeps_all_columns() -> None:
    close = _panel()
    resid = residual_panel(close, reg_window=60, min_periods=60)
    assert list(resid.columns) == list(close.columns)
    assert resid.index.equals(close.index)
    assert resid.index.tz is not None
    assert resid.iloc[:60].isna().all().all()  # leading window NaN
    assert resid.iloc[200:].notna().all().all()


def test_residual_strips_pure_beta() -> None:
    """A stock that is exactly beta*market (no idio) must have residual ~0."""
    rng = np.random.default_rng(1)
    n = 400
    idx = pd.date_range("2010-01-04", periods=n, freq="B", tz="UTC")
    r_m = pd.Series(rng.normal(0.0004, 0.011, n), index=idx)
    r_s = 1.4 * r_m  # pure beta, zero idio
    close = pd.DataFrame({"PURE": (1 + r_s).cumprod()})
    resid = residual_panel(close, market_ret=r_m, reg_window=60, min_periods=60)["PURE"].dropna()
    assert resid.abs().max() < 1e-9


def test_target_weights_contract() -> None:
    close = _panel()
    strat = ResidualMomentum(
        reg_window=60, formation=120, skip=21, top_frac=0.4, holding_period=10, min_history=150
    )
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert w.index.equals(close.index)
    assert (w.to_numpy() >= -1e-9).all()  # long-only
    row_sums = w.sum(axis=1)
    nonzero = row_sums[row_sums > 1e-9]
    assert np.allclose(nonzero, 1.0, atol=1e-9)  # invested rows sum to 1
    assert (row_sums.iloc[:150] == 0.0).all()  # nothing before min_history


def test_handles_leading_nans() -> None:
    close = _panel()
    close.iloc[:100, close.columns.get_loc("S2")] = np.nan  # late listing
    strat = ResidualMomentum(
        reg_window=60, formation=120, skip=21, top_frac=0.4, holding_period=5, min_history=150
    )
    w = strat.target_weights(close)  # must not raise
    assert not w.isna().any().any()
    assert (w["S2"].iloc[:250] == 0.0).all()  # not held before it has min_history


def test_mid_series_exit_liquidated() -> None:
    """A name masked to NaN mid-series (left the index) must carry zero weight."""
    close = _panel()
    close.iloc[400:, close.columns.get_loc("S1")] = np.nan  # delisted at row 400
    strat = ResidualMomentum(
        reg_window=60, formation=120, skip=21, top_frac=0.4, holding_period=5, min_history=150
    )
    w = strat.target_weights(close)
    assert (w["S1"].iloc[400:] == 0.0).all()


def test_no_lookahead_truncation_invariance() -> None:
    """Signal at bar t depends only on data through t: recomputing on a truncated
    panel reproduces the head of the full-panel signal exactly."""
    close = _panel(n=700, seed=7)
    strat = ResidualMomentum(
        reg_window=60, formation=120, skip=21, top_frac=0.4, holding_period=1, min_history=150
    )
    full = strat.signal(close)
    t = 500
    trunc = strat.signal(close.iloc[:t])
    pd.testing.assert_frame_equal(full.iloc[:t], trunc, check_exact=False, atol=1e-12)


def test_residual_panel_empty() -> None:
    empty = pd.DataFrame({"A": [], "B": []}, dtype=float)
    resid = residual_panel(empty, reg_window=60)
    assert resid.empty
    assert list(resid.columns) == ["A", "B"]
