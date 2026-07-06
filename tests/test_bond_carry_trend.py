"""Unit tests for BondCarryTrendFactor + BondCarryTrend strategy.

Contract (per CLAUDE.md):
  - shape / dtype / UTC-tz discipline on the inputs and outputs
  - empty and NaN-heavy inputs never raise
  - truncation invariance: signal at t is independent of anything after t
  - hand-constructed regime paths trigger the conjunctive rule correctly
    (both trend AND slope must confirm)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.bond_carry_trend import BondCarryTrendFactor
from quant.strategy.bond_carry_trend import BondCarryTrend


def _spread(dates: pd.DatetimeIndex, value: float) -> pd.Series:
    return pd.Series(value, index=dates, dtype=float)


def _bars_from_close(close: np.ndarray, start: str = "2024-01-01") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(close), freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _close_panel(names: list[str], n: int, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    data = {name: 100 + np.cumsum(rng.normal(0.02, 1.0, n)) for name in names}
    return pd.DataFrame(data, index=idx)


# ============================  Factor tests  ============================


def test_factor_rejects_bad_args() -> None:
    idx = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")
    with pytest.raises(ValueError):
        BondCarryTrendFactor(_spread(idx, 1.0), trend_window=1)
    with pytest.raises(TypeError):
        BondCarryTrendFactor(yield_spread=[1, 2, 3])  # type: ignore[arg-type]


def test_factor_output_is_binary_and_length_matches() -> None:
    close = 100 + np.arange(300).astype(float)
    bars = _bars_from_close(close)
    spread = _spread(pd.DatetimeIndex(bars["ts"]), 1.5)  # steep positive slope
    f = BondCarryTrendFactor(spread, trend_window=50)
    out = f(bars)
    assert len(out) == len(bars)
    # Only 0.0 or 1.0 — a binary regime signal.
    assert set(out.dropna().unique()).issubset({0.0, 1.0})


def test_factor_all_zero_when_spread_below_threshold() -> None:
    """Steep uptrend but flat/negative curve — regime should be OFF everywhere."""
    close = 100 + np.arange(300).astype(float)  # monotone up
    bars = _bars_from_close(close)
    spread = _spread(pd.DatetimeIndex(bars["ts"]), -0.5)  # inverted curve
    f = BondCarryTrendFactor(spread, slope_threshold=0.0, trend_window=50)
    out = f(bars)
    assert (out == 0.0).all()


def test_factor_all_zero_when_downtrend_even_with_steep_curve() -> None:
    """Positive curve but persistent downtrend — trend filter blocks all entries."""
    close = 100 - np.arange(300).astype(float) * 0.1  # monotone down
    bars = _bars_from_close(close)
    spread = _spread(pd.DatetimeIndex(bars["ts"]), 2.0)  # very steep
    f = BondCarryTrendFactor(spread, slope_threshold=0.0, trend_window=50)
    out = f(bars)
    assert (out == 0.0).all()


def test_factor_activates_when_both_conditions_hold() -> None:
    """Uptrend + steep positive curve — regime should be ON for most bars past the SMA warm-up."""
    close = 100 + np.arange(300).astype(float) * 0.5
    bars = _bars_from_close(close)
    spread = _spread(pd.DatetimeIndex(bars["ts"]), 1.5)
    f = BondCarryTrendFactor(spread, slope_threshold=0.0, trend_window=50)
    out = f(bars)
    # After the warm-up, most bars should be ON.
    assert out.iloc[100:].mean() > 0.9


def test_factor_no_lookahead_truncation_invariance() -> None:
    """Signal at bar t must be invariant to anything after t — the classic causality test."""
    rng = np.random.default_rng(7)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    spread_series = pd.Series(
        rng.uniform(-0.5, 2.0, n), index=pd.DatetimeIndex(bars_full["ts"]), dtype=float
    )

    f = BondCarryTrendFactor(spread_series, slope_threshold=0.5, trend_window=50)
    out_full = f(bars_full)
    out_short = f(bars_short)

    pd.testing.assert_series_equal(
        out_full.iloc[:300].reset_index(drop=True),
        out_short.reset_index(drop=True),
        check_names=False,
    )


def test_factor_handles_missing_spread_dates_via_ffill() -> None:
    """Yield-spread data on business days, bars on all calendar days: ffill lets weekend bars
    inherit Friday's spread. Should never NaN out the entire signal."""
    close = 100 + np.arange(300).astype(float)
    bars = _bars_from_close(close)
    # Only every 3rd date has a spread reading (holidays / sparse vendor).
    idx = pd.DatetimeIndex(bars["ts"][::3])
    spread = pd.Series(1.5, index=idx, dtype=float)
    f = BondCarryTrendFactor(spread, slope_threshold=0.0, trend_window=50)
    out = f(bars)
    # No crash; regime is active for most post-warmup bars.
    assert out.iloc[100:].mean() > 0.5


# ============================  Strategy tests  ============================


def test_strategy_rejects_bad_args() -> None:
    idx = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")
    with pytest.raises(ValueError):
        BondCarryTrend(_spread(idx, 1.0), trend_window=1)
    with pytest.raises(TypeError):
        BondCarryTrend(yield_spread=[1, 2, 3])  # type: ignore[arg-type]


def test_strategy_target_weights_shape_matches() -> None:
    close = _close_panel(["TLT", "GLD"], 300)
    spread = _spread(close.index, 1.5)
    w = BondCarryTrend(spread, trend_window=50).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)


def test_strategy_weights_sum_to_at_most_one() -> None:
    """A sleeve must never leverage — row sum is in [0, 1] at all times."""
    close = _close_panel(["TLT", "GLD", "IEF"], 300, seed=1)
    spread = _spread(close.index, 1.0)
    w = BondCarryTrend(spread, trend_window=50).target_weights(close)
    row_sums = w.sum(axis=1)
    assert (row_sums <= 1.0 + 1e-9).all()
    assert (row_sums >= 0.0).all()


def test_strategy_all_cash_when_spread_below_threshold() -> None:
    """Inverted curve everywhere → 100% cash regardless of trend."""
    close = _close_panel(["TLT", "GLD"], 300, seed=2)
    spread = _spread(close.index, -0.2)  # inverted
    w = BondCarryTrend(spread, slope_threshold=0.0, trend_window=50).target_weights(close)
    assert (w.sum(axis=1) == 0.0).all()


def test_strategy_equal_weights_when_all_active() -> None:
    """Uptrend + steep curve → both TLT and GLD active → each gets 0.5 (equal-weight)."""
    idx = pd.date_range("2010-01-01", periods=300, freq="B", tz="UTC")
    close = pd.DataFrame(
        {
            "TLT": 100 + np.arange(300, dtype=float),
            "GLD": 100 + np.arange(300, dtype=float),
        },
        index=idx,
    )
    spread = _spread(idx, 1.5)
    w = BondCarryTrend(spread, slope_threshold=0.0, trend_window=50).target_weights(close)
    # After the warm-up window, both assets active → 0.5 / 0.5.
    row_sums = w.iloc[100:].sum(axis=1)
    assert (row_sums > 0.99).all()  # near 1.0
    assert (w.iloc[100:, 0] - w.iloc[100:, 1]).abs().max() < 1e-9


def test_strategy_partial_activation_when_one_asset_uptrend() -> None:
    """TLT rising, GLD falling → only TLT active → weight [1, 0]."""
    idx = pd.date_range("2010-01-01", periods=300, freq="B", tz="UTC")
    close = pd.DataFrame(
        {
            "TLT": 100 + np.arange(300, dtype=float),  # uptrend
            "GLD": 100 - np.arange(300, dtype=float) * 0.1,  # downtrend
        },
        index=idx,
    )
    spread = _spread(idx, 1.5)
    w = BondCarryTrend(spread, slope_threshold=0.0, trend_window=50).target_weights(close)
    # After warm-up, TLT = 1.0, GLD = 0.0.
    tail = w.iloc[150:]
    assert (tail["TLT"] > 0.99).all()
    assert (tail["GLD"] < 0.01).all()


def test_strategy_no_lookahead_truncation_invariance() -> None:
    """Weights at t must not change if we chop off data after t."""
    rng = np.random.default_rng(11)
    n = 400
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    close_full = pd.DataFrame(
        {
            "TLT": 100 + np.cumsum(rng.normal(0, 1, n)),
            "GLD": 100 + np.cumsum(rng.normal(0, 1, n)),
        },
        index=idx,
    )
    close_short = close_full.iloc[:300]
    spread_full = pd.Series(rng.uniform(-0.5, 2.0, n), index=idx, dtype=float)

    strat = BondCarryTrend(spread_full, slope_threshold=0.25, trend_window=50)
    w_full = strat.target_weights(close_full)
    w_short = strat.target_weights(close_short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:300],
        w_short,
        check_names=False,
    )


def test_strategy_handles_leading_nan_close_columns() -> None:
    """One asset lists later than another (NaN leading region). Must not crash and must not
    hold the not-yet-listed asset."""
    idx = pd.date_range("2010-01-01", periods=300, freq="B", tz="UTC")
    rng = np.random.default_rng(13)
    close = pd.DataFrame(
        {
            "TLT": 100 + np.cumsum(rng.normal(0.05, 1, 300)),
            "GLD": 100 + np.cumsum(rng.normal(0.05, 1, 300)),
        },
        index=idx,
    )
    close.iloc[:100, close.columns.get_loc("GLD")] = np.nan  # GLD not yet listed
    spread = _spread(idx, 1.5)
    w = BondCarryTrend(spread, slope_threshold=0.0, trend_window=50).target_weights(close)
    assert len(w) == 300
    # No weight on GLD during its pre-listing region.
    assert (w.iloc[:100]["GLD"] == 0.0).all()


def test_strategy_slope_threshold_gates_borderline_regimes() -> None:
    """When spread is between 0 and 0.5, threshold=0 admits it, threshold=0.5 rejects it."""
    idx = pd.date_range("2010-01-01", periods=300, freq="B", tz="UTC")
    close = pd.DataFrame({"TLT": 100 + np.arange(300, dtype=float)}, index=idx)
    spread = _spread(idx, 0.3)  # a mildly positive slope

    permissive = BondCarryTrend(spread, slope_threshold=0.0, trend_window=50).target_weights(close)
    strict = BondCarryTrend(spread, slope_threshold=0.5, trend_window=50).target_weights(close)

    # After warm-up: permissive admits, strict rejects.
    assert permissive.iloc[100:].sum(axis=1).mean() > 0.9
    assert (strict.iloc[100:].sum(axis=1) == 0.0).all()
