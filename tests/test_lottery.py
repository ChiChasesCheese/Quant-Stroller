"""Unit tests for the lottery-preference factors (MAX and realized skewness).

These tests are the spec. They pin down:
  * shape / dtype (Factor ABC contract)
  * empty and NaN input tolerance
  * causality via truncation invariance (deleting bars after t must not change
    factor values at bars ≤ t)
  * numerical correctness against a hand-computed reference

Network is never hit — everything runs on synthetic bars.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.lottery import (
    MaxLottery,
    RealizedSkewness,
    _rolling_max_row_causal,
    max_lottery_score,
    realized_skew_score,
)


def _bars(n: int = 80, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    steps = rng.normal(0.0, 0.02, size=n)
    close = 100.0 * np.exp(np.cumsum(steps))
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def _panel(n: int = 120, cols: int = 6, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    steps = rng.normal(0.0, 0.02, size=(n, cols))
    prices = 100.0 * np.exp(np.cumsum(steps, axis=0))
    return pd.DataFrame(prices, index=idx, columns=[f"S{i}" for i in range(cols)])


# ---------------- Factor ABC contract ------------------------------------------------


def test_max_lottery_factor_shape_and_name() -> None:
    f = MaxLottery(window=21)
    bars = _bars(80)
    s = f(bars)
    assert s.name == "max_lottery_21"
    assert len(s) == len(bars)
    # first (window-1) bars have <window returns → NaN
    assert s.iloc[:20].isna().all()
    assert s.iloc[21:].notna().all()


def test_max_lottery_factor_ctor_rejects_bad_window() -> None:
    with pytest.raises(ValueError, match="window must be >= 2"):
        MaxLottery(window=1)


def test_max_lottery_factor_empty_bars() -> None:
    f = MaxLottery(window=5)
    empty = pd.DataFrame(
        {"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []},
        dtype=float,
    )
    s = f(empty)
    assert len(s) == 0
    assert s.name == "max_lottery_5"


def test_max_lottery_factor_handles_nan_close() -> None:
    """A NaN close bar produces two NaN returns (bars t and t+1) which propagate through rolling max."""
    f = MaxLottery(window=5)
    bars = _bars(40)
    bars.loc[10, "close"] = np.nan
    s = f(bars)
    # close[10] NaN ⇒ ret[10] NaN AND ret[11] NaN (uses close[10]).
    # Rolling max window=5 needs 5 clean returns; the last NaN return is at bar 11,
    # so bar 15 window = [11..15] still has NaN; bar 16 window = [12..16] is clean.
    assert np.isnan(s.iloc[10])
    assert np.isnan(s.iloc[15])
    assert not np.isnan(s.iloc[16])


def test_max_lottery_factor_matches_hand_computed_value() -> None:
    """A hand-constructed 6-bar series with one visible spike."""
    idx = pd.date_range("2024-01-01", periods=6, freq="B", tz="UTC")
    # returns: 0, +5%, +1%, -2%, +10%, +0% ; window=3
    close = pd.Series([100, 105, 106.05, 103.929, 114.3219, 114.3219], index=idx)
    bars = pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)
    f = MaxLottery(window=3)
    s = f(bars)
    # bar 0/1: <3 returns available → NaN
    assert np.isnan(s.iloc[0])
    assert np.isnan(s.iloc[1])
    # bar 2: rets [NaN, 0.05, ~0.01] — NaN taints rolling max → NaN
    assert np.isnan(s.iloc[2])
    # bar 3: rets [0.05, ~0.01, -0.02] → max ≈ 0.05
    assert abs(s.iloc[3] - 0.05) < 1e-6
    # bar 4: rets [~0.01, -0.02, ~0.10] → max ≈ 0.10
    assert abs(s.iloc[4] - 0.10) < 1e-4
    # bar 5: rets [-0.02, ~0.10, 0.0] → max ≈ 0.10
    assert abs(s.iloc[5] - 0.10) < 1e-4


def test_max_lottery_factor_truncation_invariance() -> None:
    """Deleting bars after t must leave factor values at t unchanged (no look-ahead)."""
    f = MaxLottery(window=10)
    bars = _bars(80)
    full = f(bars).to_numpy()
    trunc = f(bars.iloc[:50].copy()).to_numpy()
    np.testing.assert_allclose(full[:50], trunc, atol=1e-12, equal_nan=True)


# ---------------- Realized skewness -------------------------------------------------


def test_realized_skew_factor_shape_and_name() -> None:
    f = RealizedSkewness(window=21)
    bars = _bars(80)
    s = f(bars)
    assert s.name == "realized_skew_21"
    assert len(s) == len(bars)


def test_realized_skew_factor_ctor_rejects_bad_window() -> None:
    with pytest.raises(ValueError, match="window must be >= 3"):
        RealizedSkewness(window=2)


def test_realized_skew_factor_symmetric_series_is_near_zero() -> None:
    """A perfectly symmetric price path has zero return skewness at the limit."""
    idx = pd.date_range("2024-01-01", periods=200, freq="B", tz="UTC")
    rng = np.random.default_rng(42)
    # symmetric normal returns → skewness → 0 as N grows
    ret = rng.normal(0.0, 0.01, size=200)
    close = pd.Series(100.0 * np.exp(np.cumsum(ret)), index=idx)
    bars = pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)
    f = RealizedSkewness(window=100)
    s = f(bars).dropna()
    assert abs(s.iloc[-1]) < 0.5


def test_realized_skew_factor_truncation_invariance() -> None:
    f = RealizedSkewness(window=15)
    bars = _bars(90)
    full = f(bars).to_numpy()
    trunc = f(bars.iloc[:60].copy()).to_numpy()
    np.testing.assert_allclose(full[:60], trunc, atol=1e-12, equal_nan=True)


# ---------------- Wide-panel score functions ---------------------------------------


def test_max_lottery_score_panel_shape() -> None:
    close = _panel(120, 6)
    score = max_lottery_score(close, window=21)
    assert score.shape == close.shape
    assert score.index.equals(close.index)
    assert list(score.columns) == list(close.columns)
    # first window rows are all NaN (need window returns)
    assert score.iloc[:20].isna().all().all()


def test_max_lottery_score_panel_ctor_rejects_bad_window() -> None:
    close = _panel(20, 3)
    with pytest.raises(ValueError, match="window must be >= 2"):
        max_lottery_score(close, window=1)


def test_max_lottery_score_panel_causal() -> None:
    close = _panel(150, 5, seed=7)
    full = max_lottery_score(close, window=21).to_numpy()
    trunc = max_lottery_score(close.iloc[:100].copy(), window=21).to_numpy()
    np.testing.assert_allclose(full[:100], trunc, atol=1e-12, equal_nan=True)


def test_max_lottery_score_panel_matches_naive_loop() -> None:
    """The vectorized rolling.max path equals a Python-level per-row loop."""
    close = _panel(60, 4, seed=13)
    fast = max_lottery_score(close, window=15)
    slow = _rolling_max_row_causal(close, 15)
    pd.testing.assert_frame_equal(fast, slow, atol=1e-12)


def test_realized_skew_score_panel_causal() -> None:
    close = _panel(150, 5, seed=9)
    full = realized_skew_score(close, window=30).to_numpy()
    trunc = realized_skew_score(close.iloc[:100].copy(), window=30).to_numpy()
    np.testing.assert_allclose(full[:100], trunc, atol=1e-12, equal_nan=True)


def test_max_lottery_score_ordering_matches_intuition() -> None:
    """A calm asset ranks lower on MAX than a spiky asset."""
    idx = pd.date_range("2024-01-01", periods=100, freq="B", tz="UTC")
    calm = pd.Series(100 * np.exp(np.cumsum(np.full(100, 0.0005))), index=idx)
    spiky = calm.copy()
    spiky.iloc[60] = spiky.iloc[59] * 1.10  # inject a +10% spike
    close = pd.DataFrame({"CALM": calm, "SPIKY": spiky})
    score = max_lottery_score(close, window=21)
    row = score.iloc[80]  # window has cleared into steady state past bar 60
    assert row["SPIKY"] > row["CALM"]
