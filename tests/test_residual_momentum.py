"""Tests for ResidualMomentum (Blitz-Huij-Martens residual momentum).

No network: all fixtures are synthetic close panels. Covers construction
validation, residual math (beta is actually stripped), weight-frame contract,
NaN tolerance, and the no-look-ahead truncation-invariance property.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.residual_momentum import ResidualMomentum, residual_panel


def _panel(n: int = 800, seed: int = 0) -> pd.DataFrame:
    """Synthetic close panel: SPY market + 5 stocks with mixed beta + idio."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-04", periods=n, freq="B", tz="UTC")
    r_m = rng.normal(0.0003, 0.01, n)
    cols = {"SPY": r_m}
    for i, beta in enumerate([0.5, 1.0, 1.3, 1.6, 0.8]):
        idio = rng.normal(0.0, 0.012, n)
        cols[f"S{i}"] = beta * r_m + idio
    closes = {c: (1.0 + pd.Series(ret, index=idx)).cumprod() * 100.0 for c, ret in cols.items()}
    return pd.DataFrame(closes)


def test_construction_validation() -> None:
    ResidualMomentum(market_col="SPY")  # defaults OK
    with pytest.raises(ValueError):
        ResidualMomentum(market_col="SPY", top_frac=0.0)
    with pytest.raises(ValueError):
        ResidualMomentum(market_col="SPY", top_frac=1.5)
    with pytest.raises(ValueError):
        ResidualMomentum(market_col="SPY", formation=20, skip=21)
    with pytest.raises(ValueError):
        ResidualMomentum(market_col="SPY", reg_window=10)


def test_residual_panel_shape_and_market_dropped() -> None:
    close = _panel()
    resid = residual_panel(close, "SPY", reg_window=60)
    assert "SPY" not in resid.columns
    assert list(resid.columns) == ["S0", "S1", "S2", "S3", "S4"]
    assert resid.index.equals(close.index)
    assert isinstance(resid.index, pd.DatetimeIndex)
    assert resid.index.tz is not None
    # leading window is NaN (needs reg_window of history)
    assert resid.iloc[:60].isna().all().all()
    assert resid.iloc[200:].notna().all().all()


def test_residual_panel_missing_market_raises() -> None:
    close = _panel()
    with pytest.raises(ValueError):
        residual_panel(close, "NOPE", reg_window=60)


def test_residual_strips_pure_beta() -> None:
    """A stock that is *exactly* beta*market (no idiosyncratic part) must have
    a residual of ~0 after the warm-up — that is the whole point."""
    rng = np.random.default_rng(1)
    n = 400
    idx = pd.date_range("2010-01-04", periods=n, freq="B", tz="UTC")
    r_m = rng.normal(0.0004, 0.011, n)
    r_s = 1.4 * r_m  # pure beta, zero idio
    close = pd.DataFrame(
        {
            "SPY": (1 + pd.Series(r_m, index=idx)).cumprod(),
            "PURE": (1 + pd.Series(r_s, index=idx)).cumprod(),
        }
    )
    resid = residual_panel(close, "SPY", reg_window=60)["PURE"].dropna()
    assert resid.abs().max() < 1e-6


def test_target_weights_contract() -> None:
    close = _panel()
    strat = ResidualMomentum(
        "SPY",
        reg_window=60,
        formation=120,
        skip=21,
        top_frac=0.4,
        holding_period=10,
        min_history=150,
    )
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert w.index.equals(close.index)
    assert (w["SPY"] == 0.0).all()  # market never traded
    assert (w.values >= -1e-9).all()  # long-only
    row_sums = w.sum(axis=1)
    # each row sums to ~1 (invested) or 0 (warm-up / no eligible name)
    nonzero = row_sums[row_sums > 1e-9]
    assert np.allclose(nonzero, 1.0, atol=1e-9)
    assert (row_sums.iloc[:150] == 0.0).all()  # nothing before min_history


def test_handles_leading_nans() -> None:
    close = _panel()
    close.iloc[:100, close.columns.get_loc("S2")] = np.nan  # late listing
    strat = ResidualMomentum(
        "SPY",
        reg_window=60,
        formation=120,
        skip=21,
        top_frac=0.4,
        holding_period=5,
        min_history=150,
    )
    w = strat.target_weights(close)  # must not raise
    assert not w.isna().any().any()
    # S2 cannot be held before it has min_history valid closes (listed at row 100)
    assert (w["S2"].iloc[:250] == 0.0).all()


def test_no_lookahead_truncation_invariance() -> None:
    """Signal at bar t must depend only on data through t. Recomputing on a
    truncated panel must reproduce the head of the full-panel signal exactly."""
    close = _panel(n=700, seed=7)
    strat = ResidualMomentum(
        "SPY",
        reg_window=60,
        formation=120,
        skip=21,
        top_frac=0.4,
        holding_period=1,
        min_history=150,
    )
    full = strat.signal(close)
    t = 500
    trunc = strat.signal(close.iloc[:t])
    pd.testing.assert_frame_equal(full.iloc[:t], trunc, check_exact=False, atol=1e-12)


def test_residual_panel_empty() -> None:
    empty = pd.DataFrame({"SPY": [], "S0": []}, dtype=float)
    resid = residual_panel(empty, "SPY", reg_window=60)
    assert resid.empty
    assert list(resid.columns) == ["S0"]
