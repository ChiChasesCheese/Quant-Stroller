"""Unit tests for TSMOM (time-series momentum).

The strategy returns *signed* weights — a departure from the long-only
convention of the other PortfolioStrategies. The tests below pin down:

  - shape / dtype / NaN tolerance
  - constructor argument validation
  - causality: signals at t are invariant to data after t
  - sign of weights mirrors sign of past return per asset
  - vol-targeting inversely scales the absolute weight with realized vol
  - the gross-exposure cap clamps the L1 sum
  - rebalance gating preserves weights between rebalance bars
  - the strategy can drive a realistic long/short backtest end-to-end
    (verified by a tiny in-test simulator since the existing engines
    don't consume signed weights)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMOM


def _wide_close(
    n_bars: int = 400,
    n_assets: int = 3,
    seed: int = 0,
    drifts: list[float] | None = None,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_bars, freq="D", tz="UTC")
    if drifts is None:
        drifts = [0.0] * n_assets
    cols = [f"A{i}" for i in range(n_assets)]
    data = {}
    for i, c in enumerate(cols):
        shocks = rng.normal(drifts[i], 0.01, n_bars)
        data[c] = 100.0 * np.exp(np.cumsum(shocks))
    return pd.DataFrame(data, index=idx)


# -------------------------- argument validation --------------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMOM(lookback_days=5)
    with pytest.raises(ValueError):
        TSMOM(vol_window=5)
    with pytest.raises(ValueError):
        TSMOM(target_vol=0.0)
    with pytest.raises(ValueError):
        TSMOM(target_vol=-0.1)
    with pytest.raises(ValueError):
        TSMOM(gross_cap=0.0)
    with pytest.raises(ValueError):
        TSMOM(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMOM(periods_per_year=0)


# -------------------------- shape / dtype --------------------------------


def test_tsmom_empty_panel_returns_empty() -> None:
    """An empty close frame must not crash; output preserves shape."""
    empty = pd.DataFrame(columns=["A", "B"], dtype=float)
    w = TSMOM().target_weights(empty)
    assert w.shape == (0, 2)
    assert list(w.columns) == ["A", "B"]


def test_tsmom_output_shape_matches_input() -> None:
    close = _wide_close(n_bars=400, n_assets=4, seed=1)
    w = TSMOM(lookback_days=60, vol_window=20, min_history=80).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.dtypes.apply(lambda d: np.issubdtype(d, np.floating)).all()


def test_tsmom_warmup_is_zero() -> None:
    """Before min_history bars, every asset must have weight 0."""
    close = _wide_close(n_bars=300, n_assets=3, seed=2)
    s = TSMOM(lookback_days=60, vol_window=20, min_history=100, rebalance_days=1)
    w = s.target_weights(close)
    assert (w.iloc[:99] == 0).all().all()


# -------------------------- causality --------------------------------------


def test_tsmom_no_lookahead() -> None:
    """Weights at any bar t must be invariant to data after t."""
    close = _wide_close(n_bars=500, n_assets=3, seed=3)
    strat = TSMOM(lookback_days=60, vol_window=20, min_history=80, rebalance_days=1)
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:350])
    pd.testing.assert_frame_equal(
        w_full.iloc[:350].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


# -------------------------- signal logic ---------------------------------


def test_tsmom_sign_matches_past_return() -> None:
    """Sign of weight for an eligible asset must agree with sign of past return.

    Hand-construct close so the past-lookback return at the final bar is
    unambiguously positive for A0 and negative for A1 — independent of
    seed luck.
    """
    n = 400
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    # A0: monotone uptrend; A1: monotone downtrend.
    a0 = np.linspace(100, 200, n)
    a1 = np.linspace(200, 100, n)
    close = pd.DataFrame({"A0": a0, "A1": a1}, index=idx)
    s = TSMOM(lookback_days=60, vol_window=20, min_history=80, rebalance_days=1)
    w = s.target_weights(close)
    last = w.iloc[-1]
    assert last["A0"] > 0, f"A0 expected long, got {last['A0']}"
    assert last["A1"] < 0, f"A1 expected short, got {last['A1']}"


def test_tsmom_zero_signal_when_past_return_zero() -> None:
    """A constant series → past_ret == 0 → signal == 0 → weight == 0."""
    n = 300
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame({"A": np.full(n, 50.0)}, index=idx)
    w = TSMOM(lookback_days=60, vol_window=20, min_history=80, rebalance_days=1).target_weights(
        close
    )
    assert (w["A"] == 0).all()


def test_tsmom_vol_target_inverse_to_sigma() -> None:
    """Two equally-trending assets but with different vol: the lower-vol
    asset should get a *larger* absolute weight after sizing.

    The relation is
       |w_i|  proportional to  target_vol / sigma_i
    so a halved sigma doubles the leg size, before any gross cap.
    """
    n = 400
    rng = np.random.default_rng(5)
    drift = 0.0008
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    quiet = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.003, n)))  # low vol
    loud = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.020, n)))  # high vol
    close = pd.DataFrame({"QUIET": quiet, "LOUD": loud}, index=idx)
    # gross_cap=10 keeps the cap from interfering with the relation we're testing.
    s = TSMOM(
        lookback_days=60,
        vol_window=20,
        target_vol=0.10,
        gross_cap=10.0,
        min_history=80,
        rebalance_days=1,
    )
    w = s.target_weights(close)
    last = w.iloc[-1].abs()
    assert last["QUIET"] > last["LOUD"], (
        f"QUIET (low vol) leg {last['QUIET']:.4f} should exceed "
        f"LOUD (high vol) leg {last['LOUD']:.4f}"
    )


def test_tsmom_gross_cap_enforced() -> None:
    """L1 row sum of weights must not exceed gross_cap (within tiny float eps)."""
    close = _wide_close(n_bars=400, n_assets=5, seed=6)
    cap = 0.6
    w = TSMOM(
        lookback_days=60,
        vol_window=20,
        gross_cap=cap,
        min_history=80,
        rebalance_days=1,
    ).target_weights(close)
    gross = w.abs().sum(axis=1)
    assert gross.max() <= cap + 1e-9


def test_tsmom_rebalance_holds_between_dates() -> None:
    """When rebalance_days > 1, weights must be piecewise constant over each
    block of length ``rebalance_days``."""
    close = _wide_close(n_bars=400, n_assets=3, seed=7)
    rebal = 10
    w = TSMOM(
        lookback_days=60,
        vol_window=20,
        min_history=80,
        rebalance_days=rebal,
    ).target_weights(close)
    # Pick a block fully in the post-warmup region.
    start = 200
    block = w.iloc[start : start + rebal]
    # All rows inside the block must equal the first row.
    first = block.iloc[0]
    for r in range(1, len(block)):
        np.testing.assert_array_equal(block.iloc[r].values, first.values)


# -------------------------- NaN-tolerance --------------------------------


def test_tsmom_handles_leading_nans_per_asset() -> None:
    """Asset listed mid-sample (leading NaNs) must not contaminate the
    other assets' weights and must remain zero until eligible."""
    close = _wide_close(n_bars=400, n_assets=2, seed=8, drifts=[0.0008, 0.0008])
    # Asset A1 starts 200 bars in.
    close.iloc[:200, 1] = np.nan
    w = TSMOM(lookback_days=60, vol_window=20, min_history=80, rebalance_days=1).target_weights(
        close
    )
    # A1's weights for the leading NaN region must all be 0.
    assert (w.iloc[:200, 1] == 0).all()
    # A0 must still produce non-zero weights after its own warmup.
    assert (w.iloc[150:, 0] != 0).any()


# -------------------- end-to-end smoke through a long/short simulator -----


def _ls_equity(close: pd.DataFrame, weights: pd.DataFrame, fees_bps: float = 5.0) -> pd.Series:
    """Tiny long/short simulator. ``weights`` may be signed; ``fees_bps``
    charged on the L1 change in weights per bar. Returns are computed at
    the bar following the weight decision (causal lag)."""
    rets = close.pct_change().fillna(0.0)
    w_exec = weights.shift(1).fillna(0.0)
    port_ret = (w_exec * rets).sum(axis=1)
    turn = w_exec.diff().abs().sum(axis=1).fillna(w_exec.abs().sum(axis=1))
    cost = turn * fees_bps / 1e4
    net = port_ret - cost
    return (1.0 + net).cumprod()


def test_tsmom_end_to_end_simulator_smoke() -> None:
    """Full pipeline: generate close → compute weights → simulate equity.
    We only assert the equity curve is finite and the simulator is causal
    (no NaNs from look-ahead). No claim about Sharpe — that's the
    research note's job, not a unit test's."""
    close = _wide_close(n_bars=500, n_assets=4, seed=9, drifts=[0.0006, -0.0003, 0.0004, 0.0])
    strat = TSMOM(
        lookback_days=60,
        vol_window=20,
        target_vol=0.10,
        gross_cap=1.0,
        min_history=80,
        rebalance_days=21,
    )
    w = strat.target_weights(close)
    eq = _ls_equity(close, w, fees_bps=5.0)
    assert len(eq) == len(close)
    assert np.isfinite(eq).all()
    # Net exposure can be negative — check by checking row sums of weight DataFrame:
    net = w.sum(axis=1)
    # With mixed drifts, at least one bar must have non-trivial signed positions.
    assert (net.abs() > 0).any()
