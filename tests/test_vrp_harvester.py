"""Unit tests for VRPHarvester.

Test contract (per CLAUDE.md):
  - constructor argument validation
  - empty / short / NaN-heavy bars must not crash
  - causality: signals at bar t are invariant to data after t
  - hand-constructed example: entries fire when VRP exceeds the threshold
  - regression: missing ref_vol coverage → no entries fire
  - smoke through VBTEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.vrp_harvester import VRPHarvester


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_ref_vol(bars: pd.DataFrame, value: float) -> pd.Series:
    return pd.Series(value, index=pd.DatetimeIndex(bars["ts"]), name="ref_vol")


# -----------------------------  Constructor tests  -----------------------------


def test_rejects_bad_args() -> None:
    bars = _bars_from_close(np.arange(50.0))
    rv = _flat_ref_vol(bars, 0.20)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv, rv_window=1)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv, smooth_window=0)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv, entry_threshold=0.0, exit_threshold=0.5)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv, trend_window=1)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv, max_hold=-1)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv, periods_per_year=0)


def test_rejects_non_series_ref_vol() -> None:
    with pytest.raises(TypeError):
        VRPHarvester(ref_vol=[0.2, 0.2, 0.2])  # type: ignore[arg-type]


def test_rejects_tz_naive_ref_vol() -> None:
    idx = pd.date_range("2020-01-01", periods=50, freq="D")  # tz-naive
    rv = pd.Series(0.20, index=idx)
    with pytest.raises(ValueError):
        VRPHarvester(ref_vol=rv)


def test_rejects_non_datetime_index() -> None:
    rv = pd.Series([0.2, 0.3, 0.4], index=[0, 1, 2])
    with pytest.raises(TypeError):
        VRPHarvester(ref_vol=rv)


# -----------------------------  Behaviour tests  -----------------------------


def test_constant_price_no_signal_under_vol_filter() -> None:
    """Flat price → RV = 0. With ref_vol > 0 the VRP is always wide, so
    the strategy would enter on the first valid bar (trend filter willing).
    With the trend filter the close == SMA so close > SMA is False → still
    no entry. This pins down the "trend-filter blocks ties" contract."""
    bars = _bars_from_close(np.full(60, 100.0))
    rv = _flat_ref_vol(bars, 0.20)
    strat = VRPHarvester(ref_vol=rv, rv_window=10, smooth_window=2, trend_window=20, max_hold=0)
    sig = strat.signals(bars)
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_constant_price_no_trend_filter_enters() -> None:
    """Same setup but no trend filter: a positive ref_vol with zero RV
    must produce at least one entry once the rolling windows are warm."""
    bars = _bars_from_close(np.full(80, 100.0))
    rv = _flat_ref_vol(bars, 0.20)
    strat = VRPHarvester(ref_vol=rv, rv_window=10, smooth_window=2, trend_window=None, max_hold=0)
    sig = strat.signals(bars)
    assert sig.long_entries.any()


def test_short_input_does_not_crash() -> None:
    bars = _bars_from_close(np.array([100.0, 101.0, 102.0]))
    rv = _flat_ref_vol(bars, 0.20)
    strat = VRPHarvester(ref_vol=rv, rv_window=21, trend_window=200)
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 3
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_handles_leading_nan_close() -> None:
    rng = np.random.default_rng(0)
    n = 300
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:50] = np.nan
    bars = _bars_from_close(close)
    rv = _flat_ref_vol(bars, 0.20)
    sig = VRPHarvester(
        ref_vol=rv, rv_window=21, smooth_window=5, trend_window=100, max_hold=0
    ).signals(bars)
    assert len(sig.long_entries) == n
    # No entries can fire in the NaN region (rv NaN there).
    assert not sig.long_entries.iloc[:50].any()


def test_missing_ref_vol_coverage_blocks_entries() -> None:
    """If ref_vol doesn't overlap the bars window at all, the asof merge
    yields NaN → vrp NaN → no entries / no exits.
    """
    bars = _bars_from_close(np.linspace(100, 120, 200))
    # ref_vol indexed in a totally different calendar year, no overlap
    far_idx = pd.date_range("1990-01-01", periods=200, freq="D", tz="UTC")
    rv = pd.Series(0.20, index=far_idx)
    strat = VRPHarvester(ref_vol=rv, rv_window=21, smooth_window=2, trend_window=50, max_hold=0)
    sig = strat.signals(bars)
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_high_ref_vol_triggers_entry_in_uptrend() -> None:
    """A clean uptrend with quiet realized vol and a high ref_vol must
    produce at least one entry. We use a deterministic linear ramp + a
    high constant ref_vol = 0.5 (≈ 50% annualized). RV on a smooth ramp
    is tiny, so VRP is dominated by ref_vol and stays positive."""
    n = 300
    close = np.linspace(100, 200, n)
    bars = _bars_from_close(close)
    rv = _flat_ref_vol(bars, 0.50)
    strat = VRPHarvester(
        ref_vol=rv,
        rv_window=21,
        smooth_window=5,
        trend_window=50,
        entry_threshold=0.0,
        exit_threshold=-0.05,
        max_hold=0,
    )
    sig = strat.signals(bars)
    assert sig.long_entries.any()


def test_exit_fires_when_ref_vol_drops() -> None:
    """Step-down ref_vol: high in the first half (long), then crashes to
    below realized vol in the second half (force-exit). We must observe at
    least one exit after the crash."""
    rng = np.random.default_rng(1)
    n = 400
    # Sustained uptrend with mild vol — RV ~ 0.15 annualized in the second half
    close = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, n)))
    bars = _bars_from_close(close)
    # First half ref_vol = 0.5 (wide VRP, long), second half = 0.05 (collapsed)
    half = n // 2
    rv_vals = np.r_[np.full(half, 0.50), np.full(n - half, 0.05)]
    rv = pd.Series(rv_vals, index=pd.DatetimeIndex(bars["ts"]))
    strat = VRPHarvester(
        ref_vol=rv,
        rv_window=21,
        smooth_window=5,
        trend_window=50,
        entry_threshold=0.0,
        exit_threshold=-0.02,
        max_hold=0,
    )
    sig = strat.signals(bars)
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    last_entry = int(sig.long_entries[sig.long_entries].index[-1])
    last_exit = int(sig.long_exits[sig.long_exits].index[-1])
    assert last_exit > last_entry


def test_max_hold_force_exits() -> None:
    """With entry on day 1 and ref_vol kept high forever, max_hold must
    still force an exit after the configured number of bars."""
    n = 300
    close = np.linspace(100, 200, n)
    bars = _bars_from_close(close)
    rv = _flat_ref_vol(bars, 0.50)
    strat = VRPHarvester(
        ref_vol=rv,
        rv_window=10,
        smooth_window=2,
        trend_window=20,
        entry_threshold=0.0,
        exit_threshold=-0.05,
        max_hold=7,
    )
    sig = strat.signals(bars)
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        exit_idxs = sig.long_exits[sig.long_exits].index
        assert any(int(i) <= first_entry + strat.max_hold + 1 for i in exit_idxs)


def test_no_lookahead() -> None:
    """Causality: signals at bar t must be invariant to data after t."""
    rng = np.random.default_rng(2)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)

    # Same ref_vol over the full window (so truncation can't affect it).
    rv_full = pd.Series(
        np.linspace(0.10, 0.40, n),
        index=pd.DatetimeIndex(bars_full["ts"]),
    )
    rv_short = rv_full.iloc[:300]

    strat_full = VRPHarvester(
        ref_vol=rv_full, rv_window=21, smooth_window=5, trend_window=100, max_hold=0
    )
    strat_short = VRPHarvester(
        ref_vol=rv_short, rv_window=21, smooth_window=5, trend_window=100, max_hold=0
    )
    sig_full = strat_full.signals(bars_full)
    sig_short = strat_short.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:300].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_runs_under_vbt_engine() -> None:
    """End-to-end smoke through the VBT engine."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(3)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    rv = _flat_ref_vol(bars, 0.30)
    strat = VRPHarvester(ref_vol=rv, rv_window=21, smooth_window=5, trend_window=50, max_hold=0)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
