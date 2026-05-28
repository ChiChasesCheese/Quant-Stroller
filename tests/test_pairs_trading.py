"""Unit tests for the PairsTrading cointegration strategy.

Test contract (per CLAUDE.md):
  - constructor argument validation
  - dtype / shape of the four-field Signal, on a two-leg frame
  - empty / too-short / NaN inputs do not crash and emit no spurious trades
  - the hedge-ratio beta recovers a known synthetic relationship
  - against a hand-built mean-reverting spread, entries fire at the extremes
    and exits fire on reversion, on the correct (long vs short) side
  - causality: signal at bar t is invariant to data after t (truncation test)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import PairsTrading


def _pair_bars(y: np.ndarray, x: np.ndarray) -> pd.DataFrame:
    n = len(y)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"ts": idx, "y": y.astype(float), "x": x.astype(float)}).reset_index(
        drop=True
    )


# ----------------------------  argument validation  ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(beta_window=1)
    with pytest.raises(ValueError):
        PairsTrading(z_window=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.0, exit_z=1.0)  # exit must be < entry
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, stop_z=1.5)  # stop must be > entry when on
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


def test_missing_columns_raises() -> None:
    idx = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    bars = pd.DataFrame({"ts": idx, "close": 1.0})
    with pytest.raises(ValueError):
        PairsTrading().signals(bars)


# ----------------------------  shape / dtype  ----------------------------


def test_signal_shapes_and_dtype() -> None:
    rng = np.random.default_rng(0)
    n = 300
    x = 100 + np.cumsum(rng.normal(0, 1, n))
    y = 1.5 * x + rng.normal(0, 2, n)
    sig = PairsTrading(beta_window=60, z_window=30).signals(_pair_bars(y, x))
    for s in (sig.long_entries, sig.long_exits, sig.short_entries, sig.short_exits):
        assert s is not None
        assert len(s) == n
        assert s.dtype == bool
    # An event series is mutually exclusive: cannot enter and exit the same
    # side on the same bar.
    assert not (sig.long_entries & sig.long_exits).any()
    assert not (sig.short_entries & sig.short_exits).any()


def test_empty_input_does_not_crash() -> None:
    bars = _pair_bars(np.array([]), np.array([]))
    sig = PairsTrading().signals(bars)
    assert len(sig.long_entries) == 0


def test_short_input_no_signals() -> None:
    # Fewer bars than the windows: every band is NaN → all-flat.
    y = np.array([100.0, 101.0, 102.0, 101.5, 103.0])
    x = np.array([100.0, 100.5, 101.0, 100.8, 101.2])
    sig = PairsTrading(beta_window=60, z_window=30).signals(_pair_bars(y, x))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_leading_nan_no_signals_in_nan_region() -> None:
    rng = np.random.default_rng(1)
    n = 300
    x = 100 + np.cumsum(rng.normal(0, 1, n))
    y = 1.2 * x + rng.normal(0, 2, n)
    y[:40] = np.nan
    x[:40] = np.nan
    sig = PairsTrading(beta_window=40, z_window=20).signals(_pair_bars(y, x))
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:40].any()
    assert not sig.short_entries.iloc[:40].any()


# ----------------------------  beta recovery  ----------------------------


def test_beta_recovers_known_ratio() -> None:
    """y = 2*x (in levels) → log y = log 2 + log x, so the OLS slope on logs
    is 1.0. With a level multiple the *log* hedge ratio is unity; verify the
    rolling beta converges there on a clean (noiseless) ramp."""
    n = 200
    x = np.linspace(50, 150, n)
    y = 2.0 * x
    f = PairsTrading(beta_window=60, z_window=30).frame(_pair_bars(y, x))
    beta_tail = f["beta"].dropna().iloc[-1]
    assert beta_tail == pytest.approx(1.0, abs=0.05)


# ----------------------------  trading behaviour  ----------------------------


def _mean_reverting_pair(n: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """x is a random walk; y = beta*x in logs plus a stationary AR(1) spread.
    The spread oscillates, so a z-score rule must trade it."""
    rng = np.random.default_rng(seed)
    lx = np.cumsum(rng.normal(0, 0.01, n)) + np.log(100.0)
    spread = np.zeros(n)
    phi = 0.92  # AR(1) → stationary, ~half-life log(2)/-log(phi) ≈ 8 bars
    for t in range(1, n):
        spread[t] = phi * spread[t - 1] + rng.normal(0, 0.02)
    ly = 1.0 * lx + spread
    return np.exp(ly), np.exp(lx)


def test_entries_fire_on_extreme_spread() -> None:
    y, x = _mean_reverting_pair(600, seed=7)
    strat = PairsTrading(
        beta_window=60, z_window=30, entry_z=1.5, exit_z=0.3, stop_z=0.0, max_hold=0
    )
    f = strat.frame(_pair_bars(y, x))
    sig = strat.signals(_pair_bars(y, x))
    # Some long-spread entries must coincide with a very negative z, and some
    # short-spread entries with a very positive z.
    z = f["z"]
    assert sig.long_entries.any()
    assert sig.short_entries.any()
    assert (z[sig.long_entries] <= -1.5 + 1e-9).all()
    assert (z[sig.short_entries] >= 1.5 - 1e-9).all()


def test_position_closes_on_reversion() -> None:
    """Every opened position eventually closes (reversion / stop / time)."""
    y, x = _mean_reverting_pair(600, seed=11)
    strat = PairsTrading(
        beta_window=60, z_window=30, entry_z=1.5, exit_z=0.3, stop_z=4.0, max_hold=40
    )
    sig = strat.signals(_pair_bars(y, x))
    n_long_in = int(sig.long_entries.sum())
    n_long_out = int(sig.long_exits.sum())
    n_short_in = int(sig.short_entries.sum())
    n_short_out = int(sig.short_exits.sum())
    # Exits can lag entries by at most one open position per side at series end.
    assert abs(n_long_in - n_long_out) <= 1
    assert abs(n_short_in - n_short_out) <= 1
    assert n_long_in + n_short_in > 0


def test_max_hold_forces_exit() -> None:
    """A spread that stretches and never reverts must be flushed by max_hold."""
    n = 200
    lx = np.full(n, np.log(100.0))
    # Spread jumps to a permanent offset at bar 100 and stays there: z spikes,
    # entry fires, but it never mean-reverts → only the time stop can close it.
    spread = np.zeros(n)
    spread[100:] = 0.15
    ly = lx + spread
    y, x = np.exp(ly), np.exp(lx)
    strat = PairsTrading(
        beta_window=40, z_window=20, entry_z=1.5, exit_z=0.3, stop_z=0.0, max_hold=10
    )
    sig = strat.signals(_pair_bars(y, x))
    if sig.short_entries.any():
        first_in = int(sig.short_entries[sig.short_entries].index[0])
        outs = sig.short_exits[sig.short_exits].index
        assert any(int(i) <= first_in + strat.max_hold + 1 for i in outs)


def test_no_lookahead_truncation_invariant() -> None:
    """Causality: truncating the input must leave the signal prefix bit-identical."""
    y, x = _mean_reverting_pair(500, seed=3)
    bars_full = _pair_bars(y, x)
    bars_short = bars_full.iloc[:380].reset_index(drop=True)
    strat = PairsTrading(beta_window=60, z_window=30, stop_z=4.0, max_hold=30)
    full = strat.signals(bars_full)
    short = strat.signals(bars_short)
    for field in ("long_entries", "long_exits", "short_entries", "short_exits"):
        pd.testing.assert_series_equal(
            getattr(full, field).iloc[:380].reset_index(drop=True),
            getattr(short, field).reset_index(drop=True),
            check_names=False,
        )


def test_dollar_neutral_pnl_positive_on_reverting_spread() -> None:
    """End-to-end sanity: a clean mean-reverting spread, traded with the
    causal beta hedge, should make money before costs. This guards against a
    sign error in the long/short mapping."""
    y, x = _mean_reverting_pair(800, seed=5)
    bars = _pair_bars(y, x)
    strat = PairsTrading(
        beta_window=60, z_window=30, entry_z=1.5, exit_z=0.3, stop_z=5.0, max_hold=40
    )
    f = strat.frame(bars)
    state = f["state"].to_numpy()
    beta = f["beta"].to_numpy()
    ry = pd.Series(y).pct_change().to_numpy()
    rx = pd.Series(x).pct_change().to_numpy()
    pnl = 0.0
    for t in range(1, len(state)):
        b = beta[t - 1]
        if not np.isfinite(b) or b <= 0:
            continue
        wy = 1.0 / (1.0 + b)
        wx = b / (1.0 + b)
        # Position decided at t-1, earns t's leg returns. Long spread = +Y/-X.
        pnl += state[t - 1] * (wy * ry[t] - wx * rx[t])
    assert pnl > 0.0
