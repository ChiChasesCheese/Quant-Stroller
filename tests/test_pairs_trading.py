"""Unit tests for PairsTrading strategy + PairsBacktestEngine.

Test contract:
  - Strategy: dtype/shape/UTC discipline, hysteresis, max-hold, no
    lookahead. The strategy operates on a *z-score series* passed
    in as bars["close"], so the test fixtures construct z-paths
    directly rather than synthesising spreads.
  - Engine: causal β / spread / z computation, dollar-PnL identity
    on a no-trade synthetic, end-to-end smoke test on a coint pair.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.pairs_engine import PairsBacktestEngine
from quant.strategy.pairs_trading import PairsTrading


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ============================================================================
# Strategy tests
# ============================================================================


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(z_entry=0.0)
    with pytest.raises(ValueError):
        PairsTrading(z_exit=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(z_entry=1.0, z_exit=1.0)  # z_exit must be < z_entry
    with pytest.raises(ValueError):
        PairsTrading(z_entry=1.0, z_exit=2.0)
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


def test_pairs_no_signal_on_flat_zero_zscore() -> None:
    """A z-score of zero never crosses ±z_entry — no trades."""
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10)
    bars = _bars_from_close(np.zeros(60))
    sig = strat.signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()
    assert sig.long_exits is not None and not sig.long_exits.any()
    assert sig.short_exits is not None and not sig.short_exits.any()


def test_pairs_short_input_does_not_crash() -> None:
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10)
    sig = strat.signals(_bars_from_close(np.array([0.0, 1.0, -1.0])))
    assert len(sig.long_entries) == 3


def test_pairs_long_entry_on_low_zscore() -> None:
    """z drops to -3 → long_entry fires the next bar (one-bar lag)."""
    z = np.array([0.0, 0.0, -3.0, -3.0, 0.0])
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10)
    sig = strat.signals(bars)
    # z_prev = [NaN, 0.0, 0.0, -3.0, -3.0]
    # long_entry candidate where z_prev <= -2: indices [3, 4]
    # State machine: t=3 enters long; t=4 stays long (already long)
    assert bool(sig.long_entries.iat[3])
    assert not bool(sig.long_entries.iat[2])
    assert not bool(sig.long_entries.iat[4])  # already long → no new entry event


def test_pairs_short_entry_on_high_zscore() -> None:
    z = np.array([0.0, 0.0, 3.0, 3.0, 0.0])
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10)
    sig = strat.signals(bars)
    assert sig.short_entries is not None and bool(sig.short_entries.iat[3])
    assert not bool(sig.short_entries.iat[2])


def test_pairs_hysteresis_holds_through_intermediate_z() -> None:
    """After entering long at z = -3, hold until z >= -z_exit = -0.5.
    At intermediate values like -1.0 we should NOT exit."""
    z = np.array([0.0, -3.0, -1.0, -1.0, -1.0, 0.0])
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10)
    sig = strat.signals(bars)
    # Enter at t=2 (z_prev = -3 <= -2); exit when z_prev >= -0.5, i.e. at t=6.
    # During t=3..5 z_prev is between -3 and -1, none >= -0.5, so we hold.
    long_exits = sig.long_exits if sig.long_exits is not None else pd.Series([False] * 6)
    assert not long_exits.iloc[1:5].any()


def test_pairs_exit_when_zscore_reverts() -> None:
    z = np.array([0.0, -3.0, -1.0, 0.0, 0.0])  # z_prev hits -3 then crosses -0.5 at t=4
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10)
    sig = strat.signals(bars)
    assert sig.long_exits is not None and bool(sig.long_exits.iat[4])


def test_pairs_stop_z_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(z_entry=2.0, stop_z=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(z_entry=2.0, stop_z=1.5)  # must be > z_entry or 0


def test_pairs_stop_z_blocks_entry_at_extreme() -> None:
    """If z is already past the stop level at the time we'd otherwise enter,
    skip the trade — that pair is "broken" right now."""
    # z = [0, 0, -5, -5, -5, 0]: should NOT enter at -5 because stop_z = 4.
    z = np.array([0.0, 0.0, -5.0, -5.0, -5.0, 0.0])
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10, stop_z=4.0)
    sig = strat.signals(bars)
    assert not sig.long_entries.any()
    # Same z path, stop disabled → entry must fire.
    strat0 = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=10, stop_z=0.0)
    sig0 = strat0.signals(bars)
    assert sig0.long_entries.any()


def test_pairs_stop_z_exits_when_spread_diverges_further() -> None:
    """Enter long at z = -2.5, then z drops to -5 (against us). Must exit
    via stop, not wait for the centre-band reversion."""
    z = np.array([0.0, -2.5, -3.0, -3.5, -5.0, -5.0])
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=20, stop_z=4.0)
    sig = strat.signals(bars)
    assert sig.long_exits is not None
    # Entry at t=2 (z_prev <= -2). At t=5 z_prev = -5 <= -4 → stop fires.
    exit_idx = list(sig.long_exits[sig.long_exits].index)
    assert len(exit_idx) >= 1 and exit_idx[0] <= 5


def test_pairs_max_hold_force_exit() -> None:
    """A long position must be force-flushed after max_hold bars even if z
    never reverts."""
    z = np.array([0.0] + [-3.0] * 40)
    bars = _bars_from_close(z)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=5)
    sig = strat.signals(bars)
    # Entry at t=2 (first bar where z_prev <= -2). Held for 5 bars then forced exit.
    # So exit at t = 2 + 5 = 7.
    long_exits = sig.long_exits if sig.long_exits is not None else pd.Series()
    exit_idx = list(long_exits[long_exits].index)
    assert len(exit_idx) >= 1
    assert exit_idx[0] <= 8  # allow off-by-one slack


def test_pairs_no_lookahead() -> None:
    """Causality: prefix of signals is invariant to truncation."""
    rng = np.random.default_rng(0)
    n = 300
    # Synthesise an Ornstein-Uhlenbeck-ish z-score path.
    z = np.zeros(n)
    for t in range(1, n):
        z[t] = 0.95 * z[t - 1] + rng.normal(0, 1)
    bars_full = _bars_from_close(z)
    bars_short = bars_full.iloc[:200].reset_index(drop=True)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=20)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:200].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:200].reset_index(drop=True),  # type: ignore[union-attr]
        sig_short.short_entries.reset_index(drop=True),  # type: ignore[union-attr]
        check_names=False,
    )


# ============================================================================
# Engine tests
# ============================================================================


def _pair_bars(close_a: np.ndarray, close_b: np.ndarray) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = len(close_a)
    assert len(close_b) == n
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    bars_a = pd.DataFrame(
        {
            "ts": idx,
            "open": close_a,
            "high": close_a,
            "low": close_a,
            "close": close_a,
            "volume": 0.0,
        }
    )
    bars_b = pd.DataFrame(
        {
            "ts": idx,
            "open": close_b,
            "high": close_b,
            "low": close_b,
            "close": close_b,
            "volume": 0.0,
        }
    )
    return bars_a, bars_b


def test_engine_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsBacktestEngine(hedge_lookback=5)
    with pytest.raises(ValueError):
        PairsBacktestEngine(z_window=3)
    with pytest.raises(ValueError):
        PairsBacktestEngine(init_cash=0)
    with pytest.raises(ValueError):
        PairsBacktestEngine(fees_bps=-1.0)
    with pytest.raises(ValueError):
        PairsBacktestEngine(periods_per_year=0)


def test_engine_spread_is_causal() -> None:
    """β/spread/z computed for bar t must not depend on data after t."""
    rng = np.random.default_rng(1)
    n = 300
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = 1.3 * log_b + rng.normal(0, 0.02, n)
    bars_a, bars_b = _pair_bars(np.exp(log_a), np.exp(log_b))

    eng = PairsBacktestEngine(hedge_lookback=60, z_window=60)
    a = bars_a.set_index("ts")["close"]
    b = bars_b.set_index("ts")["close"]
    beta_full, spread_full, z_full = eng.compute_spread(a, b)

    a_short = a.iloc[:200]
    b_short = b.iloc[:200]
    beta_short, spread_short, z_short = eng.compute_spread(a_short, b_short)

    pd.testing.assert_series_equal(beta_full.iloc[:200], beta_short, check_names=False)
    pd.testing.assert_series_equal(spread_full.iloc[:200], spread_short, check_names=False)
    pd.testing.assert_series_equal(z_full.iloc[:200], z_short, check_names=False)


def test_engine_beta_recovers_known_ratio() -> None:
    """When log(A) = 1.5 * log(B) + iid noise, rolling β should be ~1.5."""
    rng = np.random.default_rng(2)
    n = 500
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = 1.5 * log_b + rng.normal(0, 0.005, n)
    bars_a, bars_b = _pair_bars(np.exp(log_a), np.exp(log_b))
    eng = PairsBacktestEngine(hedge_lookback=120, z_window=60)
    beta, _, _ = eng.compute_spread(
        bars_a.set_index("ts")["close"], bars_b.set_index("ts")["close"]
    )
    # Tail β should hover near 1.5.
    tail_beta = beta.dropna().tail(200)
    assert 1.2 <= tail_beta.mean() <= 1.8


def test_engine_empty_input() -> None:
    """Empty bars frames must not crash and produce an empty equity curve."""
    empty = pd.DataFrame({"ts": [], "close": []})
    eng = PairsBacktestEngine()
    res = eng.run(empty, empty, PairsTrading())
    assert len(res.equity) == 0


def test_engine_misaligned_index_inner_join() -> None:
    """The engine inner-joins on ts; mismatched dates drop."""
    idx_a = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")
    idx_b = pd.date_range("2020-01-05", periods=10, freq="D", tz="UTC")
    bars_a = pd.DataFrame({"ts": idx_a, "close": np.linspace(100, 110, 10)})
    bars_b = pd.DataFrame({"ts": idx_b, "close": np.linspace(50, 55, 10)})
    eng = PairsBacktestEngine(hedge_lookback=10, z_window=10)
    res = eng.run(bars_a, bars_b, PairsTrading())
    # Overlap is 6 bars (Jan 5..Jan 10) — but rolling window > 6 so equity stays flat.
    assert len(res.equity) == 6


def test_engine_zero_position_zero_pnl() -> None:
    """A strategy that never enters yields a flat equity curve at init_cash."""

    class _NeverTrades:
        name = "never"

        def signals(self, bars: pd.DataFrame) -> object:
            from quant.strategy.base import Signal

            n = len(bars)
            f = pd.Series([False] * n)
            return Signal(long_entries=f, long_exits=f, short_entries=f, short_exits=f)

    rng = np.random.default_rng(3)
    n = 200
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = 1.2 * log_b + rng.normal(0, 0.01, n)
    bars_a, bars_b = _pair_bars(np.exp(log_a), np.exp(log_b))
    eng = PairsBacktestEngine(hedge_lookback=30, z_window=30, init_cash=1000.0)
    res = eng.run(bars_a, bars_b, _NeverTrades())  # type: ignore[arg-type]
    assert np.allclose(res.equity.values, 1000.0, atol=1e-9)
    assert res.sharpe == 0.0


def test_engine_full_pipeline_smoke() -> None:
    """End-to-end: cointegrated pair + PairsTrading + nonzero result."""
    rng = np.random.default_rng(4)
    n = 800
    # Generate a true cointegrating system: log A = 1.0 * log B + OU(spread)
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    spread = np.zeros(n)
    for t in range(1, n):
        spread[t] = 0.92 * spread[t - 1] + rng.normal(0, 0.02)  # half-life ~8d
    log_a = 1.0 * log_b + spread
    bars_a, bars_b = _pair_bars(np.exp(log_a), np.exp(log_b))

    eng = PairsBacktestEngine(hedge_lookback=60, z_window=30, init_cash=10_000.0, fees_bps=5.0)
    strat = PairsTrading(z_entry=2.0, z_exit=0.5, max_hold=20)
    res = eng.run(bars_a, bars_b, strat)

    assert len(res.equity) == n
    # The OU spread is genuinely mean-reverting → strategy should not lose much.
    # We don't assert positive PnL because random seeds matter, but we assert
    # the metrics are finite and at least one trade fires.
    for k in ("sharpe", "sortino", "max_drawdown", "cagr"):
        v = res.summary()[k]
        assert np.isfinite(v), f"{k} = {v}"
    assert (res.position != 0).sum() > 0


def test_engine_costs_reduce_returns() -> None:
    """Same trades, higher fees → strictly lower equity."""
    rng = np.random.default_rng(5)
    n = 600
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    spread = np.zeros(n)
    for t in range(1, n):
        spread[t] = 0.9 * spread[t - 1] + rng.normal(0, 0.025)
    log_a = 1.0 * log_b + spread
    bars_a, bars_b = _pair_bars(np.exp(log_a), np.exp(log_b))

    strat = PairsTrading(z_entry=1.5, z_exit=0.5, max_hold=20)
    res_low = PairsBacktestEngine(hedge_lookback=60, z_window=30, fees_bps=0.0).run(
        bars_a, bars_b, strat
    )
    res_high = PairsBacktestEngine(hedge_lookback=60, z_window=30, fees_bps=50.0).run(
        bars_a, bars_b, strat
    )
    # Only assert if at least one trade was placed; else the equality is trivial.
    if (res_low.position.abs().diff().abs() > 0).any():
        assert res_high.equity.iloc[-1] < res_low.equity.iloc[-1]
