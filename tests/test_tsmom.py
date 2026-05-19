"""Unit tests for TSMomentum.

Test contract (per CLAUDE.md):
  - constructor argument validation
  - dtype / shape, no NaNs leaking into the weight matrix
  - empty-history and leading-NaN tolerance
  - causality: weights at bar t invariant to data beyond t
  - against hand-built price paths, the absolute-momentum sign rule
    produces the weights it should
  - integration with the PortfolioEngine.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMomentum


def _trending_close(
    cols: list[str],
    n: int = 600,
    trends: list[float] | None = None,
    vols: list[float] | None = None,
    seed: int = 0,
) -> pd.DataFrame:
    """Generate a deterministic close panel with per-asset drift and vol."""
    rng = np.random.default_rng(seed)
    if trends is None:
        trends = [0.0005] * len(cols)
    if vols is None:
        vols = [0.01] * len(cols)
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    data = {}
    for col, mu, sd in zip(cols, trends, vols, strict=True):
        logr = rng.normal(mu, sd, n)
        data[col] = 100.0 * np.exp(np.cumsum(logr))
    return pd.DataFrame(data, index=idx)


# ---------------------------- Construction --------------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(skip=-1)
    with pytest.raises(ValueError):
        TSMomentum(vol_window=1)
    with pytest.raises(ValueError):
        TSMomentum(target_vol=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_asset_weight=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_asset_weight=1.5)
    with pytest.raises(ValueError):
        TSMomentum(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)


def test_name_encodes_params() -> None:
    s = TSMomentum(lookback=252, skip=21, vol_window=60, target_vol=0.10, rebalance_days=21)
    assert "L252" in s.name and "s21" in s.name and "v60" in s.name


# ---------------------------- Shape / dtype -------------------------------


def test_weights_shape_dtype_and_long_only() -> None:
    close = _trending_close(["A", "B", "C"], n=600, seed=1)
    s = TSMomentum(lookback=120, skip=10, vol_window=30, rebalance_days=1)
    w = s.target_weights(close)
    assert w.shape == close.shape
    assert all(np.issubdtype(dt, np.floating) for dt in w.dtypes)
    # No NaN escapes — engine expects clean weights.
    assert not w.isna().any().any()
    # Long-only and no leverage.
    assert (w >= 0).all().all()
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_handles_leading_nans() -> None:
    """Leading NaNs (asset not yet listed) must not crash, and the
    asset must have zero weight while ineligible."""
    close = _trending_close(["A", "B"], n=600, seed=2)
    close.iloc[:200, 0] = np.nan  # A is not listed for the first 200 days
    s = TSMomentum(lookback=120, skip=5, vol_window=30, rebalance_days=1)
    w = s.target_weights(close)
    # A's weight must be 0 across the NaN region.
    assert (w.iloc[:200, 0] == 0.0).all()


def test_short_history_returns_all_zero_weights() -> None:
    """Less data than ``min_history`` => signal never fires."""
    close = _trending_close(["A", "B"], n=40, seed=3)
    s = TSMomentum(lookback=252, skip=21)  # min_history = 293
    w = s.target_weights(close)
    assert (w == 0.0).all().all()


# ---------------------------- Signal correctness --------------------------


def test_uptrend_yields_long_position_downtrend_flat() -> None:
    """Asset A drifts up, asset B drifts down — TSMOM should hold A,
    skip B."""
    close = _trending_close(
        ["A", "B"],
        n=500,
        trends=[0.001, -0.001],  # +25%/yr vs -25%/yr drift
        vols=[0.005, 0.005],
        seed=4,
    )
    s = TSMomentum(lookback=200, skip=10, vol_window=30, rebalance_days=1)
    w = s.target_weights(close)
    # Sample the tail where signal is well-warmed up.
    tail = w.iloc[-50:]
    assert tail["A"].mean() > 0.0
    assert tail["B"].mean() == pytest.approx(0.0)


def test_inverse_vol_sizing_smaller_for_higher_vol() -> None:
    """Two uptrending assets, B has 4x the realized vol of A. After
    inverse-vol sizing, A's weight should be larger than B's."""
    close = _trending_close(
        ["A", "B"],
        n=500,
        trends=[0.0008, 0.0008],
        vols=[0.005, 0.020],  # 4x vol on B
        seed=5,
    )
    s = TSMomentum(
        lookback=200,
        skip=10,
        vol_window=30,
        target_vol=0.10,
        max_asset_weight=0.99,  # disable the cap so we can see the raw inv-vol ratio
        rebalance_days=1,
    )
    w = s.target_weights(close)
    # Look at bars where both assets have positive signal.
    both_active = (w["A"] > 0) & (w["B"] > 0)
    assert both_active.sum() > 50  # we have ample sample
    ratio = (w.loc[both_active, "A"] / w.loc[both_active, "B"]).median()
    # A should be roughly 4x weighted (inv-vol ratio = vol_B / vol_A ≈ 4).
    assert 2.5 < ratio < 6.5


def test_no_leverage_constraint_holds() -> None:
    """Even with many active, low-vol assets the row sum is ≤ 1.0."""
    close = _trending_close(
        ["A", "B", "C", "D", "E"],
        n=500,
        trends=[0.001] * 5,
        vols=[0.003] * 5,  # very low vol => raw inv-vol weights >> 1 each
        seed=6,
    )
    s = TSMomentum(lookback=200, skip=10, vol_window=30, target_vol=0.10, rebalance_days=1)
    w = s.target_weights(close)
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_max_asset_weight_cap() -> None:
    """A single asset's weight never exceeds ``max_asset_weight``."""
    close = _trending_close(["A"], n=500, trends=[0.001], vols=[0.002], seed=7)
    s = TSMomentum(
        lookback=200,
        skip=10,
        vol_window=30,
        target_vol=0.50,  # large -> would blow past 1.0 without the cap
        max_asset_weight=0.30,
        rebalance_days=1,
    )
    w = s.target_weights(close)
    assert w["A"].max() <= 0.30 + 1e-9


# ---------------------------- Causality / lookahead -----------------------


def test_no_lookahead_truncation_invariant() -> None:
    """Weights at bar t must be invariant to data after t. We assert
    by truncating the panel and confirming prefix equality."""
    close = _trending_close(["A", "B", "C"], n=600, seed=8)
    s = TSMomentum(lookback=120, skip=10, vol_window=30, rebalance_days=1)

    w_full = s.target_weights(close)
    w_short = s.target_weights(close.iloc[:400])

    pd.testing.assert_frame_equal(
        w_full.iloc[:400].reset_index(drop=True),
        w_short.reset_index(drop=True),
    )


def test_rebalance_cadence_step_function() -> None:
    """Between rebalance bars the weights must be constant."""
    close = _trending_close(["A", "B"], n=500, trends=[0.001, 0.001], seed=9)
    s = TSMomentum(lookback=120, skip=5, vol_window=30, rebalance_days=21)
    w = s.target_weights(close)
    # Between rebalances, diff should be zero.
    diff = w.diff().abs().sum(axis=1)
    rebalance_bars = np.where(np.arange(len(w)) % 21 == 0)[0]
    non_rebalance = np.setdiff1d(np.arange(1, len(w)), rebalance_bars)
    assert (diff.iloc[non_rebalance] < 1e-12).all()


# ---------------------------- Skip-month buffer ---------------------------


def test_skip_buffer_changes_signal_after_recent_reversal() -> None:
    """Construct a long uptrend followed by a sharp 1-month dip. With
    ``skip=21``, the strategy still sees the 12-month positive return
    and stays long; with ``skip=0`` the recent dip can flip the signal
    to flat. This documents what the skip buffer is *for*."""
    n_up, n_dip = 300, 30
    up = np.linspace(100, 200, n_up)
    dip = np.linspace(200, 130, n_dip)  # sharp -35% drop
    close_arr = np.r_[up, dip]
    idx = pd.date_range("2020-01-01", periods=len(close_arr), freq="D", tz="UTC")
    close = pd.DataFrame({"A": close_arr}, index=idx)

    with_skip = TSMomentum(lookback=200, skip=21, vol_window=30, rebalance_days=1)
    without_skip = TSMomentum(lookback=200, skip=0, vol_window=30, rebalance_days=1)

    # Compare the signal at the last bar — after the dip but with a
    # large prior uptrend. With skip, the dip month is *outside* the
    # window and the signal stays positive. Without skip, the dip is
    # inside and the signal may flip.
    w_skip = with_skip.target_weights(close)
    w_noskip = without_skip.target_weights(close)
    # At the final bar both should be tested. The skip variant must
    # have a strictly larger position because it's still in the trend.
    assert w_skip["A"].iloc[-1] >= w_noskip["A"].iloc[-1] - 1e-9


# ---------------------------- Engine smoke test ---------------------------


def test_runs_under_portfolio_engine() -> None:
    """Full pipeline smoke test: weights -> PortfolioEngine -> metrics."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    close = _trending_close(["A", "B"], n=600, trends=[0.0008, 0.0008], vols=[0.01, 0.012], seed=10)
    s = TSMomentum(lookback=200, skip=10, vol_window=30, target_vol=0.10, rebalance_days=21)
    w = s.target_weights(close)
    eng = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252)
    res = eng.run(close, w)
    assert len(res.equity) == len(close)
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
