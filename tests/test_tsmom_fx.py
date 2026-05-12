"""Unit tests for ``TSMomFX`` time-series momentum on FX baskets.

Test contract (per CLAUDE.md):
  - Constructor validates arguments and rejects bad ones.
  - Output shape/dtype: same shape as input ``close`` panel, ``float`` dtype.
  - Long-only & sum-to-1-or-less row constraint on every bar.
  - Causality: a synthetic late-bar shock to ``close`` must not retroactively
    move weights on earlier bars (truncation invariance).
  - Sign mechanics: on a hand-constructed two-asset panel where one asset
    is in clear positive trend and the other in clear negative trend, only
    the positive-trend asset gets weight.
  - Inverse-vol mechanics: when two assets share the same positive sign,
    the lower-vol asset receives the larger weight.
  - Empty / NaN-heavy / single-row inputs do not raise.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom_fx import TSMomFX

# -----------------------------  Helpers  ---------------------------------


def _wide_close(arr: "np.ndarray[tuple[int, ...], np.dtype[np.float64]]", columns: list[str]) -> pd.DataFrame:
    """Wrap a 2D array as a (ts by asset) close panel with a UTC index."""
    n = arr.shape[0]
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(arr, index=idx, columns=columns)


# -----------------------------  Construction  ----------------------------


def test_construct_defaults() -> None:
    s = TSMomFX()
    assert s.mom_lookback == 252
    assert s.vol_lookback == 60
    assert s.rebalance_days == 21
    assert s.min_vol == 1e-4
    assert s.name == "tsmom_fx"


def test_construct_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomFX(mom_lookback=10)
    with pytest.raises(ValueError):
        TSMomFX(vol_lookback=2)
    with pytest.raises(ValueError):
        TSMomFX(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMomFX(min_vol=0.0)
    with pytest.raises(ValueError):
        TSMomFX(min_vol=-1.0)


# -----------------------------  Shape / dtype  ---------------------------


def test_output_shape_and_dtype() -> None:
    n = 400
    rng = np.random.default_rng(0)
    arr = 1.0 + np.cumsum(rng.normal(0, 0.005, (n, 3)), axis=0)
    close = _wide_close(arr, ["EUR", "JPY", "GBP"])
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=21)
    w = s.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == ["EUR", "JPY", "GBP"]
    assert w.index.equals(close.index)
    assert w.dtypes.eq(float).all()


def test_output_long_only_and_sum_le_one() -> None:
    n = 400
    rng = np.random.default_rng(1)
    arr = 1.0 + np.cumsum(rng.normal(0, 0.005, (n, 4)), axis=0)
    close = _wide_close(arr, list("ABCD"))
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=5)
    w = s.target_weights(close)
    assert (w >= -1e-12).all().all()
    row_sums = w.sum(axis=1)
    # Tolerance for floating-point summation noise.
    assert (row_sums <= 1.0 + 1e-9).all()
    # And whenever the row sum is strictly positive, it is ~ 1 (sum-to-1
    # on the active basket; partial cash only via the rebalance mask).
    active = row_sums[row_sums > 1e-9]
    assert np.allclose(active.values, 1.0, atol=1e-9)


def test_warmup_is_zero() -> None:
    """Before mom_lookback bars elapse, no asset can have a sign signal,
    so weights must be exactly zero (cash)."""
    n = 200
    rng = np.random.default_rng(2)
    arr = 1.0 + np.cumsum(rng.normal(0, 0.005, (n, 3)), axis=0)
    close = _wide_close(arr, ["A", "B", "C"])
    s = TSMomFX(mom_lookback=100, vol_lookback=20, rebalance_days=1)
    w = s.target_weights(close)
    # Bars [0 ... mom_lookback] have no return computed; signal NaN -> weight 0.
    assert (w.iloc[: s.mom_lookback + 1] == 0).all().all()


# -----------------------------  Causality  -------------------------------


def test_truncation_invariance_no_lookahead() -> None:
    """Truncating the panel at bar T must leave weights[:T] identical to
    the weights computed on the full panel. If any future bar leaks into
    the calculation, this will fail."""
    n = 500
    rng = np.random.default_rng(3)
    arr = 1.0 + np.cumsum(rng.normal(0, 0.004, (n, 3)), axis=0)
    close = _wide_close(arr, ["A", "B", "C"])
    s = TSMomFX(mom_lookback=120, vol_lookback=30, rebalance_days=5)
    full = s.target_weights(close)

    cut = 350
    truncated = s.target_weights(close.iloc[:cut])
    # The most recent bar of the truncated panel may legitimately differ
    # from `full.iloc[cut-1]` ONLY if the strategy uses close[t] in the
    # signal at t. Our spec shifts everything by 1, so equality should
    # hold strictly through cut-1.
    pd.testing.assert_frame_equal(
        full.iloc[:cut].reset_index(drop=True),
        truncated.reset_index(drop=True),
        check_names=False,
    )


# -----------------------------  Sign mechanics  --------------------------


def test_only_uptrending_asset_gets_weight() -> None:
    """Construct two assets: one strictly increasing, one strictly
    decreasing. After warm-up, the strategy must put 100% on the riser
    and 0% on the sinker."""
    n = 400
    t = np.arange(n)
    up = 1.0 + 0.001 * t
    dn = 2.0 - 0.001 * t
    arr = np.column_stack([up, dn])
    close = _wide_close(arr, ["UP", "DN"])
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=1)
    w = s.target_weights(close)

    # After warm-up the up asset is the only positive trailing return.
    tail = w.iloc[100:]
    assert (tail["UP"] > 0.999).all()
    assert (tail["DN"] == 0).all()


def test_all_assets_downtrend_means_cash() -> None:
    """If no asset has positive trailing return, the basket is empty (cash)."""
    n = 400
    t = np.arange(n)
    dn1 = 2.0 - 0.001 * t
    dn2 = 1.5 - 0.0005 * t
    arr = np.column_stack([dn1, dn2])
    close = _wide_close(arr, ["DN1", "DN2"])
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=1)
    w = s.target_weights(close)
    tail = w.iloc[100:]
    assert (tail.sum(axis=1) == 0).all()


# ----------------------------  Inverse-vol mechanics  --------------------


def test_lower_vol_asset_gets_larger_weight_when_both_long() -> None:
    """Two assets both with positive trailing return, but one is calmer.
    The calmer asset should receive a strictly larger inverse-vol weight."""
    n = 400
    rng = np.random.default_rng(4)
    # Build geometric Brownian-like series with same drift but different vols.
    drift = 0.0005
    high_vol = 0.02
    low_vol = 0.005
    r_high = rng.normal(drift, high_vol, n)
    r_low = rng.normal(drift, low_vol, n)
    p_high = np.cumprod(1 + r_high)
    p_low = np.cumprod(1 + r_low)
    arr = np.column_stack([p_high, p_low])
    close = _wide_close(arr, ["HIGHVOL", "LOWVOL"])
    s = TSMomFX(mom_lookback=60, vol_lookback=30, rebalance_days=1)
    w = s.target_weights(close)
    # Pick a rebalance bar deep in the sample where both are likely long.
    tail = w.iloc[200:]
    # Among bars where both got positive weight, lowvol must dominate.
    both_long = tail[(tail["HIGHVOL"] > 0) & (tail["LOWVOL"] > 0)]
    assert len(both_long) > 30, "expected many bars where both are long"
    assert (both_long["LOWVOL"] > both_long["HIGHVOL"]).mean() > 0.95


# -----------------------------  Rebalance cadence  -----------------------


def test_weights_piecewise_constant_between_rebalances() -> None:
    n = 400
    rng = np.random.default_rng(5)
    arr = 1.0 + np.cumsum(rng.normal(0, 0.005, (n, 3)), axis=0)
    close = _wide_close(arr, ["A", "B", "C"])
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=21)
    w = s.target_weights(close)
    # Weights only allowed to change every 21 bars (after warm-up).
    tail = w.iloc[100:]
    diffs = tail.diff().abs().sum(axis=1)
    # In bars not aligned with the rebalance offset, the L1 change must be 0.
    bars_index_in_full = np.arange(len(w))[100:]
    nonrebal = bars_index_in_full % 21 != 0
    assert np.allclose(diffs.values[nonrebal], 0.0, atol=1e-12)


# -----------------------------  Robustness  ------------------------------


def test_empty_panel_does_not_crash() -> None:
    close = _wide_close(np.zeros((0, 3)), ["A", "B", "C"])
    s = TSMomFX()
    w = s.target_weights(close)
    assert w.shape == (0, 3)


def test_single_row_panel_does_not_crash() -> None:
    close = _wide_close(np.ones((1, 3)), ["A", "B", "C"])
    s = TSMomFX()
    w = s.target_weights(close)
    assert w.shape == (1, 3)
    # No look-back possible ⇒ everything is zero.
    assert (w == 0).all().all()


def test_pegged_series_handled_by_min_vol_floor() -> None:
    """A perfectly pegged currency has zero realized vol. The min_vol
    floor must prevent infinity / NaN in the weight."""
    n = 400
    t = np.arange(n)
    up = 1.0 + 0.001 * t
    peg = np.full(n, 1.0)
    arr = np.column_stack([up, peg])
    close = _wide_close(arr, ["UP", "PEG"])
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=1, min_vol=1e-4)
    w = s.target_weights(close)
    # No infinities, no NaNs.
    assert np.isfinite(w.to_numpy()).all()
    # PEG has trailing return == 0, sign signal is False (not > 0), so
    # its weight must be zero — UP captures 100%.
    tail = w.iloc[100:]
    assert (tail["PEG"] == 0).all()
    assert (tail["UP"] > 0.99).all()


def test_leading_nan_columns_tolerated() -> None:
    """A late-listed asset (leading NaNs) must not break the basket."""
    n = 400
    rng = np.random.default_rng(6)
    arr = 1.0 + np.cumsum(rng.normal(0, 0.005, (n, 3)), axis=0)
    close = _wide_close(arr, ["A", "B", "C"])
    # B starts only after bar 150.
    close.iloc[:150, close.columns.get_loc("B")] = np.nan
    s = TSMomFX(mom_lookback=60, vol_lookback=20, rebalance_days=1)
    w = s.target_weights(close)
    assert np.isfinite(w.to_numpy()).all()
    # Before bar 150 + lookback, B has insufficient data ⇒ weight 0.
    assert (w["B"].iloc[:150] == 0).all()
