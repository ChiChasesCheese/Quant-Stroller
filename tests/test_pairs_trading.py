"""Unit tests for cointegration pairs trading.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy / short inputs do not crash
  - causality: any signal at bar t is invariant to data after t
  - against hand-constructed spread paths, long/short entries, reversion
    exits, the divergence stop and the time-stop fire where the z-score
    logic predicts they must
  - the rolling hedge ratio matches a known closed-form slope
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import (
    PairsTrading,
    build_spread,
    rolling_hedge_ratio,
)


def _spread_bars(spread: np.ndarray) -> pd.DataFrame:
    n = len(spread)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(spread.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 0.0}
    ).reset_index(drop=True)


# ---------------------------  Hedge ratio  ---------------------------


def test_rolling_hedge_ratio_recovers_known_slope() -> None:
    """y = 2*x exactly → rolling slope is exactly 2 once the window fills."""
    rng = np.random.default_rng(0)
    x = pd.Series(rng.normal(0, 1, 200))
    y = 2.0 * x
    beta = rolling_hedge_ratio(y, x, window=30)
    assert beta.iloc[:29].isna().all()  # window not yet full
    assert beta.iloc[30:].dropna().sub(2.0).abs().max() == pytest.approx(0.0, abs=1e-9)


def test_rolling_hedge_ratio_zero_variance_is_nan() -> None:
    x = pd.Series(np.ones(50))  # zero variance regressor
    y = pd.Series(np.arange(50, dtype=float))
    beta = rolling_hedge_ratio(y, x, window=10)
    assert beta.dropna().empty


def test_rolling_hedge_ratio_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        rolling_hedge_ratio(pd.Series([1.0, 2.0]), pd.Series([1.0, 2.0]), window=1)


# ----------------------------  Spread builder  ----------------------------


def test_build_spread_shape_and_dtype() -> None:
    rng = np.random.default_rng(1)
    n = 120
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    a = pd.Series(100 + np.cumsum(rng.normal(0, 1, n)).clip(-50, None) + 60, index=idx)
    b = pd.Series(100 + np.cumsum(rng.normal(0, 1, n)).clip(-50, None) + 60, index=idx)
    sp = build_spread(a, b, beta_window=30)
    assert list(sp.columns) == ["ts", "open", "high", "low", "close", "volume", "beta"]
    assert len(sp) == n
    assert sp["close"].dtype == float
    # leading rows (window not full) have NaN beta hence NaN spread
    assert sp["close"].iloc[:29].isna().all()
    assert sp["close"].iloc[40:].notna().any()


def test_build_spread_log_requires_positive() -> None:
    a = pd.Series([1.0, -2.0, 3.0])
    b = pd.Series([1.0, 2.0, 3.0])
    with pytest.raises(ValueError):
        build_spread(a, b, beta_window=2, use_log=True)


def test_build_spread_no_lookahead() -> None:
    """Spread on the retained prefix is invariant to appended future data."""
    rng = np.random.default_rng(2)
    n = 300
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    a = pd.Series(np.exp(np.cumsum(rng.normal(0, 0.01, n))) * 100, index=idx)
    b = pd.Series(np.exp(np.cumsum(rng.normal(0, 0.01, n))) * 100, index=idx)
    full = build_spread(a, b, beta_window=40)
    short = build_spread(a.iloc[:200], b.iloc[:200], beta_window=40)
    pd.testing.assert_series_equal(
        full["close"].iloc[:200].reset_index(drop=True),
        short["close"].reset_index(drop=True),
        check_names=False,
    )


# ----------------------------  Strategy: args  ----------------------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(z_window=1)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.0, exit_z=1.0)  # entry must exceed exit
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, stop_z=1.5)  # stop must exceed entry
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


def test_pairs_disabled_stop_is_allowed() -> None:
    strat = PairsTrading(entry_z=2.0, stop_z=0.0)
    assert strat.stop_z == 0.0


# --------------------------  Strategy: degenerate  --------------------------


def test_pairs_no_signal_on_constant_spread() -> None:
    """Zero-variance spread → z undefined → no trades, no crash."""
    strat = PairsTrading(z_window=20)
    sig = strat.signals(_spread_bars(np.full(80, 3.0)))
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_pairs_short_input_does_not_crash() -> None:
    strat = PairsTrading(z_window=60)
    sig = strat.signals(_spread_bars(np.arange(5, dtype=float)))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_pairs_handles_leading_nan() -> None:
    rng = np.random.default_rng(3)
    spread = np.cumsum(rng.normal(0, 1, 300))
    spread[:40] = np.nan
    sig = PairsTrading(z_window=30).signals(_spread_bars(spread))
    assert len(sig.long_entries) == 300
    assert not sig.long_entries.iloc[:40].any()
    assert not sig.short_entries.iloc[:40].any()


# --------------------------  Strategy: trade logic  --------------------------


def test_pairs_long_entry_on_negative_z_then_reversion_exit() -> None:
    """Spread plunges far below its mean (z << -entry) then snaps back to the
    mean (|z| < exit). Expect one long entry followed by a long exit."""
    base = np.full(40, 0.0)
    base[:39] = np.random.default_rng(4).normal(0, 0.5, 39)
    spread = np.concatenate([base, [-6.0], [0.0], [0.0]])  # plunge, then revert
    strat = PairsTrading(z_window=20, entry_z=2.0, exit_z=0.5, stop_z=10.0)
    sig = strat.signals(_spread_bars(spread))
    assert sig.long_entries.any()
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    assert sig.long_exits[first_entry + 1 :].any()
    assert not sig.short_entries.any()


def test_pairs_short_entry_on_positive_z() -> None:
    base = np.random.default_rng(5).normal(0, 0.5, 39)
    spread = np.concatenate([base, [6.0], [0.0], [0.0]])
    strat = PairsTrading(z_window=20, entry_z=2.0, exit_z=0.5, stop_z=10.0)
    sig = strat.signals(_spread_bars(spread))
    assert sig.short_entries is not None and sig.short_entries.any()
    assert not sig.long_entries.any()


def test_pairs_stop_fires_on_persistent_divergence() -> None:
    """An abrupt, sustained step far beyond the entry band spikes the z-score
    past the stop before the rolling window absorbs it — the hard stop must
    flatten us. (With population std over the window, a single bar's z is
    bounded ~sqrt(z_window), so a meaningful stop needs the wider window.)"""
    noise = np.random.default_rng(6).normal(0, 0.2, 100)
    step = np.full(10, -3.0)  # abrupt, large vs the quiet-period std
    spread = np.concatenate([noise, step])
    # max_hold disabled so only the divergence stop (or reversion) can flatten.
    strat = PairsTrading(z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=0)
    pos = strat.position(_spread_bars(spread))
    assert (pos > 0.5).any()  # entered long
    entry_idx = int(pos[pos > 0.5].index[0])
    assert (pos.iloc[entry_idx:] == 0.0).any()  # stopped back to flat


def test_pairs_max_hold_time_stop() -> None:
    """A spread that stays dislocated (never reverts, never hits the stop)
    must still be flushed by the time-stop."""
    noise = np.random.default_rng(7).normal(0, 0.5, 39)
    plateau = np.full(30, -3.0)  # |z|>entry but < stop, never reverts
    spread = np.concatenate([noise, plateau])
    strat = PairsTrading(z_window=20, entry_z=2.0, exit_z=0.5, stop_z=10.0, max_hold=5)
    pos = strat.position(_spread_bars(spread))
    assert (pos > 0.5).any()
    entry_idx = int(pos[pos > 0.5].index[0])
    # forced flat within max_hold+1 bars of entry
    window = pos.iloc[entry_idx : entry_idx + strat.max_hold + 2]
    assert (window == 0.0).any()


def test_pairs_signal_state_consistency() -> None:
    """Entries/exits are the diff of the signed position state."""
    rng = np.random.default_rng(8)
    spread = np.cumsum(rng.normal(0, 1, 400))
    strat = PairsTrading(z_window=30, entry_z=1.5, exit_z=0.4, stop_z=5.0)
    pos = strat.position(_spread_bars(spread))
    sig = strat.signals(_spread_bars(spread))
    prev = pos.shift(1, fill_value=0.0)
    assert sig.long_entries.equals(((pos > 0.5) & (prev <= 0.5)).reset_index(drop=True))
    assert sig.short_entries is not None
    assert sig.short_entries.equals(((pos < -0.5) & (prev >= -0.5)).reset_index(drop=True))


def test_pairs_no_lookahead() -> None:
    """Causality: signals on the prefix are bit-identical when future bars are
    truncated away."""
    rng = np.random.default_rng(9)
    n = 500
    spread = np.cumsum(rng.normal(0, 1, n))
    strat = PairsTrading(z_window=40, entry_z=2.0, exit_z=0.5, stop_z=5.0, max_hold=20)
    full = strat.signals(_spread_bars(spread))
    short = strat.signals(_spread_bars(spread[:350]))
    for field in ("long_entries", "long_exits", "short_entries", "short_exits"):
        f_full = getattr(full, field)
        f_short = getattr(short, field)
        pd.testing.assert_series_equal(
            f_full.iloc[:350].reset_index(drop=True),
            f_short.reset_index(drop=True),
            check_names=False,
        )


def test_pairs_runs_under_vbt_engine() -> None:
    """Smoke test through the long-only VBT pipeline (plumbing only)."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(10)
    n = 500
    price = 100 + np.cumsum(rng.normal(0, 1, n))  # positive series as a stand-in
    bars = _spread_bars(price)
    strat = PairsTrading(z_window=30, entry_z=1.5, exit_z=0.4, stop_z=5.0)
    res = VBTEngine(init_cash=100_000.0, fees_bps=2.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
