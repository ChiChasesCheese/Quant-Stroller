"""Unit tests for PairsZScore strategy + RollingZScore factor.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline.
  - bad args raise.
  - empty / NaN-heavy inputs do not crash.
  - causality: signals at bar t are invariant to data at t+1.
  - against hand-constructed spread paths, entries / exits fire where
    the z-score logic predicts they must.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.spread import RollingZScore
from quant.strategy.pairs_zscore import PairsZScore


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_bars(n: int = 80, level: float = 0.0) -> pd.DataFrame:
    return _bars_from_close(np.full(n, level, dtype=float))


# -----------------------------  Factor tests  -----------------------------


def test_zscore_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        RollingZScore(window=1)


def test_zscore_flat_series_is_nan() -> None:
    """std == 0 on a flat window → z is NaN (not inf, not zero)."""
    z = RollingZScore(window=10)(_flat_bars(40))
    assert z.isna().all()
    assert z.name == "zscore_10"


def test_zscore_matches_manual_formula() -> None:
    """Recompute the last z manually and compare."""
    rng = np.random.default_rng(0)
    x = np.cumsum(rng.normal(0, 1, 200))
    bars = _bars_from_close(x)
    w = 30
    z = RollingZScore(window=w)(bars)
    tail = x[-w:]
    expected = (x[-1] - tail.mean()) / tail.std(ddof=0)
    assert z.iloc[-1] == pytest.approx(expected, rel=1e-9, abs=1e-9)


# ---------------------------  Strategy tests  ----------------------------


def test_pairs_zscore_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsZScore(lookback=1)
    with pytest.raises(ValueError):
        PairsZScore(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsZScore(exit_z=-0.1)
    with pytest.raises(ValueError):
        # exit_z >= entry_z must fail
        PairsZScore(entry_z=2.0, exit_z=2.0)
    with pytest.raises(ValueError):
        # stop_z must exceed entry_z
        PairsZScore(entry_z=2.0, stop_z=1.5)
    with pytest.raises(ValueError):
        PairsZScore(max_hold=-1)


def test_pairs_zscore_flat_spread_emits_nothing() -> None:
    """A constant spread has zero variance → z is NaN throughout, no signals."""
    strat = PairsZScore(lookback=10, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=5)
    sig = strat.signals(_flat_bars(60, level=0.0))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None
    assert sig.short_exits is not None
    assert not sig.short_entries.any()
    assert not sig.short_exits.any()


def test_pairs_zscore_short_input_does_not_crash() -> None:
    """Series shorter than lookback → all-NaN z → no signals."""
    strat = PairsZScore(lookback=60, entry_z=2.0)
    sig = strat.signals(_flat_bars(10))
    assert len(sig.long_entries) == 10
    assert not sig.long_entries.any()


def test_pairs_zscore_handles_leading_nan() -> None:
    """Leading NaNs in the spread are tolerated and produce no signals there."""
    rng = np.random.default_rng(1)
    n = 200
    s = np.cumsum(rng.normal(0, 1, n))
    s[:30] = np.nan
    bars = _bars_from_close(s)
    sig = PairsZScore(lookback=20, entry_z=1.5).signals(bars)
    assert len(sig.long_entries) == n
    # No signals can fire while the rolling moments are NaN.
    assert not sig.long_entries.iloc[:30].any()
    assert sig.short_entries is not None
    assert not sig.short_entries.iloc[:30].any()


def test_pairs_zscore_long_entry_fires_on_low_z() -> None:
    """A spread that suddenly plunges below its rolling band must trigger a long."""
    # 100 bars of stationary noise centered at 0, then a single deep dip.
    rng = np.random.default_rng(2)
    s = rng.normal(0, 1.0, 200)
    s[150] = -5.0  # ~5 sigma deviation, well past entry_z=2
    bars = _bars_from_close(s)
    sig = PairsZScore(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=6.0, max_hold=10).signals(bars)
    assert sig.long_entries.any()
    # And it should fire near our injected shock (within a few bars).
    assert sig.long_entries.iloc[148:155].any()


def test_pairs_zscore_short_entry_fires_on_high_z() -> None:
    rng = np.random.default_rng(3)
    s = rng.normal(0, 1.0, 200)
    s[120] = +5.0
    bars = _bars_from_close(s)
    sig = PairsZScore(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=6.0, max_hold=10).signals(bars)
    assert sig.short_entries is not None
    assert sig.short_entries.any()
    assert sig.short_entries.iloc[118:125].any()


def test_pairs_zscore_max_hold_force_closes() -> None:
    """Spread sits below the lower band for longer than max_hold → time-stop exit."""
    n = 200
    s = np.zeros(n)
    # 100 bars of stationary noise to seed the rolling mean.
    rng = np.random.default_rng(4)
    s[:100] = rng.normal(0, 1, 100)
    # Then drop to a low level and stay there — never reverts.
    s[100:] = -3.0
    bars = _bars_from_close(s)
    strat = PairsZScore(lookback=40, entry_z=2.0, exit_z=0.5, stop_z=10.0, max_hold=5)
    sig = strat.signals(bars)
    entries = np.flatnonzero(sig.long_entries.to_numpy())
    exits_arr = np.flatnonzero(sig.long_exits.to_numpy())
    assert len(entries) >= 1
    assert len(exits_arr) >= 1
    first_entry = int(entries[0])
    # The first exit after entry must be within max_hold bars.
    after = exits_arr[exits_arr > first_entry]
    assert len(after) >= 1
    assert int(after[0]) - first_entry <= strat.max_hold


def test_pairs_zscore_stop_z_force_closes_on_widening() -> None:
    """When in a long (z low) and z keeps falling past -stop_z, exit on stop."""
    n = 200
    rng = np.random.default_rng(5)
    s = rng.normal(0, 1.0, n)
    s[150] = -2.5  # triggers long entry
    s[151] = -6.0  # widens past stop_z=4 the next bar
    bars = _bars_from_close(s)
    strat = PairsZScore(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=50)
    sig = strat.signals(bars)
    entries = np.flatnonzero(sig.long_entries.to_numpy())
    exits_arr = np.flatnonzero(sig.long_exits.to_numpy())
    assert len(entries) >= 1
    first_entry = int(entries[0])
    after = exits_arr[exits_arr > first_entry]
    assert len(after) >= 1
    # The stop should fire within a couple of bars of entry, well before max_hold.
    assert int(after[0]) - first_entry <= 3


def test_pairs_zscore_no_lookahead() -> None:
    """Truncating the input must leave the prefix of all four signal series
    bit-identical — the canonical causality check."""
    rng = np.random.default_rng(6)
    n = 400
    s = np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(s)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    strat = PairsZScore(lookback=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=20)
    full = strat.signals(bars_full)
    short = strat.signals(bars_short)
    for name in ("long_entries", "long_exits", "short_entries", "short_exits"):
        a = getattr(full, name).iloc[:300].reset_index(drop=True)
        b = getattr(short, name).reset_index(drop=True)
        pd.testing.assert_series_equal(a, b, check_names=False)


def test_pairs_zscore_one_position_at_a_time_per_side() -> None:
    """While a long is open, no second long_entry should fire on the same side
    before its corresponding exit. (Cumulative entries minus exits is in {0,1}.)"""
    rng = np.random.default_rng(7)
    n = 500
    s = np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(s)
    sig = PairsZScore(lookback=40, entry_z=1.2, exit_z=0.3, stop_z=4.0, max_hold=20).signals(bars)
    long_state = (sig.long_entries.astype(int) - sig.long_exits.astype(int)).cumsum()
    assert (long_state >= 0).all()
    assert (long_state <= 1).all()
    assert sig.short_entries is not None
    assert sig.short_exits is not None
    short_state = (sig.short_entries.astype(int) - sig.short_exits.astype(int)).cumsum()
    assert (short_state >= 0).all()
    assert (short_state <= 1).all()


def test_pairs_zscore_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline. We feed it a spread series
    (synthesized as an AR(1)) and confirm the engine produces finite metrics."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(8)
    n = 600
    # AR(1) spread with phi=0.9 (half-life ~6.6 bars) plus noise around level 100.
    eps = rng.normal(0, 1, n)
    s = np.zeros(n)
    for t in range(1, n):
        s[t] = 0.9 * s[t - 1] + eps[t]
    # The VBT engine treats "close" as a tradable price; for the smoke test
    # we shift the AR(1) into positive territory.
    bars = _bars_from_close(s + 100.0)
    strat = PairsZScore(lookback=40, entry_z=1.5, exit_z=0.3, stop_z=4.0, max_hold=15)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
