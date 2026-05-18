"""Unit tests for PairsZReversion + ols_hedge_ratio / rolling_spread.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1]
  - the bidirectional state machine flips correctly across constructed
    paths (long-then-flat-then-short, time-stop, flip-prevention)
  - hedge-ratio helper matches the math against a known OLS slope
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.base import Signal
from quant.strategy.pairs_zreversion import (
    PairsZReversion,
    ols_hedge_ratio,
    rolling_spread,
)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# --------------------------  Helper-function tests  --------------------------


def test_ols_hedge_ratio_matches_numpy() -> None:
    """β̂ from our helper must equal numpy's least-squares slope."""
    rng = np.random.default_rng(0)
    x = pd.Series(rng.normal(0, 1, 500))
    y = pd.Series(0.7 * x.to_numpy() + rng.normal(0, 0.2, 500))
    beta = ols_hedge_ratio(y, x)
    # NumPy's polyfit gives a slope+intercept; the slope must match.
    expected, _ = np.polyfit(x.to_numpy(), y.to_numpy(), 1)
    assert beta == pytest.approx(expected, rel=1e-6)


def test_ols_hedge_ratio_constant_x_returns_zero() -> None:
    """Degenerate input (no variance in x) must return 0, not NaN/raise."""
    x = pd.Series([1.0] * 100)
    y = pd.Series(np.arange(100, dtype=float))
    assert ols_hedge_ratio(y, x) == 0.0


def test_rolling_spread_no_lookahead() -> None:
    """Truncating the input on the right must not change any prior β."""
    rng = np.random.default_rng(1)
    x = pd.Series(np.cumsum(rng.normal(0, 1, 400)))
    y = pd.Series(0.8 * x.to_numpy() + np.cumsum(rng.normal(0, 0.5, 400)))
    s_full, b_full = rolling_spread(y, x, fit_window=60, refit_every=30)
    s_short, b_short = rolling_spread(
        y.iloc[:300].reset_index(drop=True),
        x.iloc[:300].reset_index(drop=True),
        fit_window=60,
        refit_every=30,
    )
    pd.testing.assert_series_equal(
        b_full.iloc[:300].reset_index(drop=True),
        b_short.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        s_full.iloc[:300].reset_index(drop=True),
        s_short.reset_index(drop=True),
        check_names=False,
    )


def test_rolling_spread_rejects_bad_args() -> None:
    x = pd.Series(np.arange(200, dtype=float))
    y = pd.Series(np.arange(200, dtype=float))
    with pytest.raises(ValueError):
        rolling_spread(y, x, fit_window=10, refit_every=30)
    with pytest.raises(ValueError):
        rolling_spread(y, x, fit_window=60, refit_every=0)


def test_rolling_spread_index_mismatch() -> None:
    x = pd.Series(np.arange(200, dtype=float))
    y = pd.Series(np.arange(200, dtype=float), index=range(1, 201))
    with pytest.raises(ValueError):
        rolling_spread(y, x, fit_window=60, refit_every=30)


# ----------------------------  Strategy tests  -----------------------------


def test_strategy_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsZReversion(z_window=1)
    with pytest.raises(ValueError):
        PairsZReversion(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsZReversion(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsZReversion(entry_z=1.0, exit_z=1.0)  # exit must be strictly less
    with pytest.raises(ValueError):
        PairsZReversion(max_hold=-1)


def test_signal_shapes_and_dtype() -> None:
    """Output series share the input length and are bool dtype."""
    bars = _bars_from_close(np.linspace(0, 1, 120))
    sig = PairsZReversion(z_window=20).signals(bars)
    assert isinstance(sig, Signal)
    assert len(sig.long_entries) == 120
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert sig.short_entries is not None
    assert sig.short_exits is not None
    assert sig.short_entries.dtype == bool
    assert sig.short_exits.dtype == bool


def test_no_signal_on_constant_spread() -> None:
    """Constant spread -> std = 0 -> z undefined -> no entries ever."""
    bars = _bars_from_close(np.full(200, 1.0))
    sig = PairsZReversion(z_window=20).signals(bars)
    assert not sig.long_entries.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_short_input_does_not_crash() -> None:
    """Series shorter than z_window: all-False signals."""
    sig = PairsZReversion(z_window=60).signals(_bars_from_close(np.arange(5.0)))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_long_entry_fires_on_oversold_spread() -> None:
    """A sharp negative shock relative to recent vol must produce a long
    entry on (or within a few bars of) the shock bar. We build a low-vol
    baseline so noise alone cannot produce a 2-sigma breach earlier."""
    n = 200
    spread = np.linspace(0.0, 0.0, n) + 0.001 * np.arange(n)
    spread[150] = -8.0  # deep oversold print vs low-noise baseline
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=20, entry_z=2.0).signals(bars)
    assert sig.long_entries.sum() >= 1
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    assert 150 <= first_entry <= 155


def test_short_entry_fires_on_overbought_spread() -> None:
    """Symmetric to the long-side test."""
    rng = np.random.default_rng(3)
    spread = rng.normal(0.0, 1.0, 200)
    spread[150] = +8.0
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=20, entry_z=2.0).signals(bars)
    assert sig.short_entries is not None
    assert sig.short_entries.sum() >= 1


def test_long_exit_on_reversion() -> None:
    """Enter long on a deep dip, then revert through the exit threshold —
    the exit must fire."""
    rng = np.random.default_rng(4)
    spread = rng.normal(0.0, 1.0, 200)
    spread[150:155] = [-8.0, -7.5, -6.0, -3.0, +0.2]  # dip then reversion
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=20, entry_z=2.0, exit_z=0.5, max_hold=0).signals(bars)
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    first_exit = int(sig.long_exits[sig.long_exits].index[0])
    assert first_exit > first_entry


def test_max_hold_force_exits() -> None:
    """A spread that dips and stays stuck (no reversion) must be force-flat
    by entry + max_hold."""
    rng = np.random.default_rng(5)
    spread = rng.normal(0.0, 1.0, 200)
    # 50 bars of warmup-noise, then a deep dip that sticks.
    spread[100] = -8.0
    spread[101:] = -4.0  # remains below entry_z threshold of -2 stdev
    bars = _bars_from_close(spread)
    strat = PairsZReversion(z_window=20, entry_z=2.0, exit_z=0.5, max_hold=5)
    sig = strat.signals(bars)
    assert sig.long_entries.any()
    entry_idx = int(sig.long_entries[sig.long_entries].index[0])
    exit_idxs = list(sig.long_exits[sig.long_exits].index)
    # Must have exited by entry + max_hold + 1
    assert any(int(e) <= entry_idx + strat.max_hold + 1 for e in exit_idxs)


def test_no_direct_flip_long_to_short() -> None:
    """The state machine must require one flat bar between a long and a
    short. Build a spread that goes from very negative to very positive in
    consecutive bars; we expect long-then-flat-then-short, not long-then-short.
    """
    rng = np.random.default_rng(6)
    spread = rng.normal(0.0, 1.0, 200)
    # Two events in a row, opposite signs.
    spread[150] = -8.0
    spread[151] = +8.0
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=20, entry_z=2.0, exit_z=0.5, max_hold=0).signals(bars)
    # If both fired, we must see at least one long_exit *before* the short_entry.
    if sig.long_entries.any():
        first_long = int(sig.long_entries[sig.long_entries].index[0])
        assert sig.short_entries is not None
        if sig.short_entries.any():
            first_short = int(sig.short_entries[sig.short_entries].index[0])
            # Must have a long_exit in between
            assert sig.long_exits.iloc[first_long:first_short].any()


def test_no_lookahead() -> None:
    """Truncating input from the right preserves all prior signals bit-exactly."""
    rng = np.random.default_rng(7)
    spread = np.cumsum(rng.normal(0.0, 1.0, 400)) - np.linspace(0, 5, 400)
    bars_full = _bars_from_close(spread)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)

    strat = PairsZReversion(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=20)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    for full, short in (
        (sig_full.long_entries, sig_short.long_entries),
        (sig_full.long_exits, sig_short.long_exits),
        (sig_full.short_entries, sig_short.short_entries),
        (sig_full.short_exits, sig_short.short_exits),
    ):
        assert full is not None and short is not None
        pd.testing.assert_series_equal(
            full.iloc[:300].reset_index(drop=True),
            short.reset_index(drop=True),
            check_names=False,
        )


def test_entry_and_exit_counts_balance() -> None:
    """For every entry there must be exactly one exit (one-to-one trade
    bookkeeping). The total state-change events must be balanced across
    each direction."""
    rng = np.random.default_rng(8)
    spread = np.cumsum(rng.normal(0.0, 1.0, 1000)) - np.linspace(0, 50, 1000)
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=20).signals(bars)
    long_e = int(sig.long_entries.sum())
    long_x = int(sig.long_exits.sum())
    assert sig.short_entries is not None and sig.short_exits is not None
    short_e = int(sig.short_entries.sum())
    short_x = int(sig.short_exits.sum())
    # An open position at the end of the sample is allowed to be unmatched.
    assert long_e - long_x in (0, 1)
    assert short_e - short_x in (0, 1)


def test_runs_under_vbt_engine() -> None:
    """Smoke test through the standard VBT backtest pipeline. The engine
    is long-only — exercising it here just confirms that the long-side
    signals are well-formed bools and that we don't crash."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(9)
    # Build a synthetic OU-ish spread that mean-reverts so the long side
    # has trades to take.
    n = 600
    eps = rng.normal(0.0, 1.0, n)
    spread = np.zeros(n)
    for t in range(1, n):
        spread[t] = 0.9 * spread[t - 1] + eps[t]
    # Shift spread into positive territory so vbt cash math is uncontroversial.
    bars = _bars_from_close(spread + 100.0)
    strat = PairsZReversion(z_window=30, entry_z=1.5, exit_z=0.3, max_hold=15)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
