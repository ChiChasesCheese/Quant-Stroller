"""Tests for the FXValue cross-sectional long-short strategy.

The strategy under test ranks currencies by the z-score of ``-log(spot)``
over a multi-year window, longs the bottom quantile (USD-cheap), shorts
the top (USD-rich), and rebalances on a periodic cadence. Tests cover:

  - constructor validation (window / quantile / period / gross bounds)
  - shape & dtype of the returned weight panel
  - dollar-neutral row-sum invariant
  - NaN tolerance (pre-listing dates, gaps)
  - lookahead immunity via the truncation test
  - known math: a contrived 3-currency case with deterministic ranks
  - PnL helper: causal shift + cost accounting
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.fx_value import FXValue, fx_long_short_returns


def _make_panel(n_days: int, n_assets: int, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-01", periods=n_days, freq="B", tz="UTC")
    # Geometric Brownian increments around 1.0 — keeps prices strictly
    # positive so log() is always defined for the test panel.
    rets = rng.normal(0.0, 0.01, size=(n_days, n_assets))
    prices = np.exp(np.cumsum(rets, axis=0))
    cols = [f"C{i}" for i in range(n_assets)]
    return pd.DataFrame(prices, index=idx, columns=cols)


# ---------------------------- constructor ---------------------------- #


def test_constructor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        FXValue(lookback=1)
    with pytest.raises(ValueError):
        FXValue(quantile=0.0)
    with pytest.raises(ValueError):
        FXValue(quantile=0.5)
    with pytest.raises(ValueError):
        FXValue(rebalance_period=0)
    with pytest.raises(ValueError):
        FXValue(gross_exposure=0.0)
    with pytest.raises(ValueError):
        FXValue(min_n_assets=1)


def test_name_is_parameterized() -> None:
    s = FXValue(lookback=252, quantile=0.25, rebalance_period=5, gross_exposure=2.0)
    assert "fx_value" in s.name
    assert "lb252" in s.name
    assert "q0.25" in s.name
    assert "r5" in s.name
    assert "g2" in s.name


# ---------------------------- shape & dtype ---------------------------- #


def test_target_weights_shape_dtype() -> None:
    close = _make_panel(800, 6)
    s = FXValue(lookback=100, quantile=0.33, rebalance_period=21)
    w = s.target_weights(close)
    assert w.shape == close.shape
    assert (w.columns == close.columns).all()
    assert (w.index == close.index).all()
    assert w.dtypes.eq(float).all()


def test_empty_input_returns_empty_frame() -> None:
    empty = pd.DataFrame(columns=["A", "B"])
    s = FXValue()
    w = s.target_weights(empty)
    assert w.empty
    assert (w.columns == empty.columns).all()


# --------------------- dollar-neutral & gross caps --------------------- #


def test_post_warmup_rows_are_dollar_neutral_or_zero() -> None:
    # 600 bars, 6 names, lookback 100 → warmup ~100 bars, plenty of weight rows.
    close = _make_panel(600, 6)
    s = FXValue(lookback=100, quantile=0.33, rebalance_period=21, gross_exposure=1.0)
    w = s.target_weights(close)
    row_sum = w.sum(axis=1)
    abs_sum = w.abs().sum(axis=1)
    # Each row either fully invested (gross ≈ 1, neutral) or flat (warmup).
    neutral_rows = abs_sum > 0
    assert (row_sum[neutral_rows].abs() < 1e-9).all()
    assert (abs_sum[neutral_rows] <= 1.0 + 1e-9).all()
    # And the strategy must have rebalanced at least once in this sample.
    assert neutral_rows.any()


def test_pre_warmup_rows_are_zero() -> None:
    close = _make_panel(400, 6)
    s = FXValue(lookback=200, quantile=0.33, rebalance_period=21)
    w = s.target_weights(close)
    # Rolling with ``min_periods=lookback`` produces the first non-NaN
    # z-score at index ``lookback - 1``. Strictly *before* that no
    # rebalance can fire, so all weights must be exactly 0.
    assert w.iloc[: s.lookback - 1].abs().sum().sum() == 0.0


def test_rebalance_period_governs_weight_changes() -> None:
    close = _make_panel(800, 6)
    period = 30
    s = FXValue(lookback=100, quantile=0.33, rebalance_period=period)
    w = s.target_weights(close)
    # Between rebalances, weights are constant (ffill of NaN); the number
    # of rows where weights actually change should be <= ceil(post-warmup
    # length / period) + 1 (boundary). Allow a small slack.
    changes = (w.diff().abs().sum(axis=1) > 1e-12).sum()
    post_warmup = (w.abs().sum(axis=1) > 0).sum()
    max_expected = (post_warmup // period) + 2
    assert int(changes) <= int(max_expected)


# ---------------------------- NaN tolerance ---------------------------- #


def test_nans_in_one_column_do_not_break_other_rankings() -> None:
    close = _make_panel(600, 5)
    # Knock out one column entirely (simulates a not-yet-listed currency
    # like Euro pre-1999). Strategy should silently drop it from rankings.
    close.iloc[:, 0] = np.nan
    s = FXValue(lookback=100, quantile=0.33, rebalance_period=21, min_n_assets=2)
    w = s.target_weights(close)
    assert w.iloc[:, 0].abs().sum() == 0.0  # dead asset never selected
    # The remaining 4 assets should still produce a neutral book on
    # rebalance rows.
    abs_sum = w.iloc[:, 1:].abs().sum(axis=1)
    row_sum = w.iloc[:, 1:].sum(axis=1)
    neutral = abs_sum > 0
    assert (row_sum[neutral].abs() < 1e-9).all()


# --------------------------- lookahead test --------------------------- #


def test_truncation_invariance_is_strict() -> None:
    """If today's weight uses future data, truncating tomorrow changes it."""
    close = _make_panel(500, 6, seed=7)
    s = FXValue(lookback=100, quantile=0.33, rebalance_period=21)
    full = s.target_weights(close)
    # Truncate at row 300 — every weight up to and including row 300 must
    # be byte-identical between the truncated and full computations. If
    # the strategy peeked at row 301 or later, the rolling-window stats at
    # row 300 would have used "future" information and the truncated
    # version (which doesn't see them) would disagree.
    truncated = s.target_weights(close.iloc[:301])
    pd.testing.assert_frame_equal(
        full.iloc[:301].reset_index(drop=True),
        truncated.reset_index(drop=True),
        check_dtype=True,
        atol=1e-12,
    )


# ---------------------------- known math ---------------------------- #


def test_three_assets_deterministic_ranking() -> None:
    """A hand-built case: one currency monotonically depreciates, one
    monotonically appreciates, one stays flat. With a quantile of 0.33
    and 3 assets, ``ceil(3*0.33) = 1`` per sleeve. The decliner ends with
    a high LOCAL/USD spot → low ``p = -log(spot)`` → low z-score → long.
    The appreciator ends with low LOCAL/USD → high p → high z → short."""
    n = 400
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    drift_up = np.linspace(0.0, 0.5, n)  # local depreciates vs USD
    drift_dn = np.linspace(0.0, -0.5, n)  # local appreciates vs USD
    flat = np.zeros(n)
    close = pd.DataFrame(
        {
            "DECLINER": np.exp(drift_up),  # ends ~1.65
            "FLAT": np.exp(flat),  # 1.0
            "APPRECIATOR": np.exp(drift_dn),  # ends ~0.61
        },
        index=idx,
    )
    s = FXValue(lookback=100, quantile=0.33, rebalance_period=21, min_n_assets=2)
    w = s.target_weights(close)
    last = w.iloc[-1]
    assert last["DECLINER"] > 0  # cheap local → long
    assert last["APPRECIATOR"] < 0  # rich local → short
    assert abs(last["FLAT"]) < 1e-12  # mid-rank → flat in tercile sleeve
    assert abs(last.sum()) < 1e-9
    assert abs(last.abs().sum() - 1.0) < 1e-9


def test_higher_quantile_widens_sleeves() -> None:
    """With 4 assets and quantile 0.5-eps the sleeves should each contain 2."""
    close = _make_panel(500, 4, seed=3)
    # ``ceil(4 * 0.49) = 2`` — exactly half each side, no overlap because
    # the picks are by sorted z-score (bottom-2 vs top-2).
    s = FXValue(lookback=100, quantile=0.49, rebalance_period=21, min_n_assets=2)
    w = s.target_weights(close)
    last = w.iloc[-1]
    assert (last > 0).sum() == 2
    assert (last < 0).sum() == 2


# ---------------------- PnL helper accounting ---------------------- #


def test_pnl_helper_is_causal_and_zero_at_t0() -> None:
    """Yesterday's weight is applied to today's bar return → the first
    bar's PnL must be exactly 0 (no carry-in position to earn off)."""
    close = _make_panel(400, 5)
    s = FXValue(lookback=80, quantile=0.33, rebalance_period=21, min_n_assets=2)
    w = s.target_weights(close)
    pnl = fx_long_short_returns(close, w, cost_bps_per_leg=2.0)
    assert pnl.shape[0] == close.shape[0]
    assert {"gross", "cost", "net", "equity"}.issubset(pnl.columns)
    assert pnl["gross"].iloc[0] == 0.0
    assert pnl["cost"].iloc[0] == 0.0


def test_pnl_helper_costs_are_nonnegative_and_zero_when_no_trade() -> None:
    close = _make_panel(400, 5)
    s = FXValue(lookback=80, quantile=0.33, rebalance_period=21, min_n_assets=2)
    w = s.target_weights(close)
    pnl = fx_long_short_returns(close, w, cost_bps_per_leg=2.0)
    assert (pnl["cost"] >= 0).all()
    # On bars that are *not* rebalance bars, dW = 0 so cost must = 0.
    # Pick any post-warmup non-rebalance bar — w didn't change between t-1
    # and t, so the executable diff at t is 0.
    weights_exec = w.shift(1).fillna(0.0)
    no_trade_mask = weights_exec.diff().abs().sum(axis=1) == 0.0
    assert (pnl.loc[no_trade_mask, "cost"] == 0.0).all()


def test_pnl_helper_matches_handworked_two_currency_case() -> None:
    """Two currencies, weights known by hand, prices known by hand.
    Verify the gross PnL formula end to end."""
    idx = pd.date_range("2020-01-01", periods=4, freq="B", tz="UTC")
    close = pd.DataFrame(
        {
            "A": [1.00, 1.10, 1.10, 1.10],  # A depreciates 10%, then flat
            "B": [1.00, 1.00, 0.90, 0.90],  # B appreciates 10% on day 2 only
        },
        index=idx,
    )
    # Hand-set the weights: hold long A / short B starting t=1, never
    # rebalance afterwards. The helper applies weights_exec = w.shift(1),
    # so the first PnL-bearing bar is t=2.
    w = pd.DataFrame(
        {
            "A": [0.0, 0.5, 0.5, 0.5],
            "B": [0.0, -0.5, -0.5, -0.5],
        },
        index=idx,
    )
    pnl = fx_long_short_returns(close, w, cost_bps_per_leg=0.0)
    # Day 1: weights_exec all 0 → gross 0.
    # Day 2: w_exec = (+0.5, -0.5). r_A = -log(1.10/1.10)=0,
    #         r_B = -log(0.90/1.00)=-log(0.9). gross = -0.5*(-log(0.9)).
    expected_day2 = -0.5 * (-np.log(0.9))
    assert pnl["gross"].iloc[2] == pytest.approx(expected_day2, abs=1e-12)
    assert pnl["gross"].iloc[1] == 0.0


def test_pnl_helper_rejects_misaligned_panels() -> None:
    close = _make_panel(100, 3)
    s = FXValue(lookback=30, quantile=0.33, rebalance_period=10, min_n_assets=2)
    w = s.target_weights(close)
    with pytest.raises(ValueError):
        fx_long_short_returns(close.iloc[:50], w, cost_bps_per_leg=2.0)
    with pytest.raises(ValueError):
        fx_long_short_returns(close, w[["C0", "C1"]], cost_bps_per_leg=2.0)
