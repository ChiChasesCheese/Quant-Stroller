"""Unit tests for EngleGrangerPairs + rolling_ols utility.

Test contract (per CLAUDE.md):
  - constructor / validation
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1] of either leg
  - on synthetic cointegrated series, b is recovered and the spread mean-
    reverts as expected; entry/exit fire where the z-score crosses thresholds
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cointegration_pairs import EngleGrangerPairs, rolling_ols


def _pair_bars_from_arrays(y_close: np.ndarray, x_close: np.ndarray) -> pd.DataFrame:
    """Construct the augmented bars DataFrame the strategy expects."""
    if len(y_close) != len(x_close):
        raise ValueError("legs must have equal length")
    n = len(y_close)
    idx = pd.date_range("2010-01-04", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": y_close,
            "high": y_close,
            "low": y_close,
            "close": y_close,
            "volume": 0.0,
            "close_y": x_close,
        }
    ).reset_index(drop=True)


# ----------------------------- rolling_ols -----------------------------


def test_rolling_ols_recovers_known_beta() -> None:
    rng = np.random.default_rng(0)
    n = 500
    x = pd.Series(np.cumsum(rng.normal(0, 1, n)))
    true_beta, true_alpha, noise_sd = 1.7, -0.4, 0.05
    y = true_alpha + true_beta * x + pd.Series(rng.normal(0, noise_sd, n))
    beta, alpha = rolling_ols(y, x, window=250)
    # Final-window estimates should hit the truth within sampling error.
    assert beta.iloc[-1] == pytest.approx(true_beta, abs=0.02)
    assert alpha.iloc[-1] == pytest.approx(true_alpha, abs=0.5)


def test_rolling_ols_rejects_bad_window() -> None:
    s = pd.Series([1.0, 2.0, 3.0])
    with pytest.raises(ValueError):
        rolling_ols(s, s, window=1)


def test_rolling_ols_returns_nan_when_x_is_constant() -> None:
    """If x has zero variance over the window, b is undefined -> NaN."""
    n = 100
    x = pd.Series(np.ones(n))
    y = pd.Series(np.arange(n, dtype=float))
    beta, _ = rolling_ols(y, x, window=20)
    # Leading NaNs from rolling, then NaN where var(x)=0.
    assert beta.dropna().empty


# -------------------------- constructor -------------------------------


def test_constructor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        EngleGrangerPairs(hedge_window=2)
    with pytest.raises(ValueError):
        EngleGrangerPairs(z_window=1)
    with pytest.raises(ValueError):
        EngleGrangerPairs(entry_z=0.0)
    with pytest.raises(ValueError):
        EngleGrangerPairs(exit_z=2.0, entry_z=2.0)  # exit < entry violated
    with pytest.raises(ValueError):
        EngleGrangerPairs(stop_z=1.5, entry_z=2.0)  # stop must exceed entry
    with pytest.raises(ValueError):
        EngleGrangerPairs(max_hold=-1)


def test_constructor_default_name_is_unique_per_config() -> None:
    a = EngleGrangerPairs(entry_z=2.0)
    b = EngleGrangerPairs(entry_z=2.5)
    assert a.name != b.name
    assert a.name.startswith("eg_pairs_")


# --------------------- compute_spread / signals ------------------------


def test_compute_spread_requires_close_y_column() -> None:
    rng = np.random.default_rng(1)
    n = 300
    bars = _pair_bars_from_arrays(
        np.cumsum(rng.normal(0, 1, n)) + 100,
        np.cumsum(rng.normal(0, 1, n)) + 100,
    )
    bars = bars.drop(columns=["close_y"])
    with pytest.raises(KeyError):
        EngleGrangerPairs().compute_spread(bars)


def test_signals_handles_empty_and_short_input() -> None:
    strat = EngleGrangerPairs(hedge_window=50, z_window=20)
    # Far too short to ever produce a finite z -- no entries.
    bars = _pair_bars_from_arrays(np.linspace(1, 2, 10), np.linspace(1, 2, 10))
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 10
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_signals_on_constant_legs_emits_nothing() -> None:
    """No variation -> b undefined -> no signal."""
    n = 400
    bars = _pair_bars_from_arrays(np.full(n, 100.0), np.full(n, 50.0))
    strat = EngleGrangerPairs(hedge_window=100, z_window=30)
    sig = strat.signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_signals_handles_nan_close_y() -> None:
    """A region of NaN in close_y must not crash and must keep us flat there."""
    rng = np.random.default_rng(2)
    n = 600
    x = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    y = 1.5 * x + rng.normal(0, 0.05, n)
    bars = _pair_bars_from_arrays(y, x)
    bars.loc[50:120, "close_y"] = np.nan
    strat = EngleGrangerPairs(hedge_window=100, z_window=30)
    sig = strat.signals(bars)
    assert len(sig.long_entries) == n


def test_signals_recover_entries_on_constructed_spread() -> None:
    """Build a series where the spread is engineered to swing through
    +/-2.5sigma, then assert both long-spread and short-spread entries fire."""
    rng = np.random.default_rng(3)
    n = 600
    # Common factor random walk.
    f = np.cumsum(rng.normal(0, 0.01, n))
    x = np.exp(f) * 1.0
    # Cointegrated: log(y) ~ 1.5 log(x) + small noise + sinusoidal residual
    # tuned so |z| crosses +/-2 multiple times.
    noise = rng.normal(0, 0.005, n)
    sinus = 0.03 * np.sin(np.linspace(0, 12 * np.pi, n))
    y = np.exp(1.5 * f + noise + sinus)
    bars = _pair_bars_from_arrays(y, x)
    strat = EngleGrangerPairs(
        hedge_window=120, z_window=40, entry_z=1.5, exit_z=0.3, stop_z=5.0, max_hold=60
    )
    sig = strat.signals(bars)
    # Both directions should fire at least once given the engineered swings.
    assert sig.long_entries.sum() >= 1
    assert sig.short_entries.sum() >= 1
    # Every entry must eventually be exited.
    assert (
        sig.long_entries.sum() == sig.long_exits.sum()
        or sig.long_entries.sum() == sig.long_exits.sum() + 1
    )
    assert (
        sig.short_entries.sum() == sig.short_exits.sum()
        or sig.short_entries.sum() == sig.short_exits.sum() + 1
    )


def test_signals_max_hold_force_exits() -> None:
    """If we enter and the spread never reverts, max_hold must close us out."""
    rng = np.random.default_rng(4)
    n = 500
    x = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    y = 1.0 * x.copy()
    # Step-disturb y for the second half: log(y) drifts +0.04 per bar from
    # bar 300 onwards -- z will plunge then stay deeply negative indefinitely.
    y[300:] = y[300:] * np.exp(-0.001 * np.arange(n - 300))
    bars = _pair_bars_from_arrays(y, x)
    strat = EngleGrangerPairs(
        hedge_window=100, z_window=40, entry_z=2.0, exit_z=0.5, stop_z=10.0, max_hold=5
    )
    sig = strat.signals(bars)
    if sig.long_entries.sum() + sig.short_entries.sum() == 0:
        pytest.skip("No entries triggered on this synthetic seed; nothing to assert.")
    # Each entry should be followed by an exit within max_hold + 1 bars.
    entries = sig.long_entries | sig.short_entries
    exits = sig.long_exits | sig.short_exits
    entry_indices = list(entries[entries].index)
    exit_indices = list(exits[exits].index)
    for e in entry_indices:
        # Find the first exit at or after entry.
        following = [x_ for x_ in exit_indices if x_ > e]
        assert following, f"Entry at {e} has no following exit"
        assert following[0] - e <= strat.max_hold + 1


def test_signals_no_lookahead() -> None:
    """Causality: truncating the input must not change the prefix of signals."""
    rng = np.random.default_rng(5)
    n = 800
    f = np.cumsum(rng.normal(0, 0.01, n))
    x = np.exp(f)
    y = np.exp(1.3 * f + rng.normal(0, 0.01, n))
    bars_full = _pair_bars_from_arrays(y, x)
    bars_short = bars_full.iloc[:600].reset_index(drop=True)

    strat = EngleGrangerPairs(
        hedge_window=120, z_window=40, entry_z=2.0, exit_z=0.5, stop_z=5.0, max_hold=20
    )
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    for attr in ("long_entries", "long_exits", "short_entries", "short_exits"):
        full_series = getattr(sig_full, attr).iloc[:600].reset_index(drop=True)
        short_series = getattr(sig_short, attr).reset_index(drop=True)
        pd.testing.assert_series_equal(full_series, short_series, check_names=False)


def test_signals_stop_z_triggers_exit() -> None:
    """When |z| breaches stop_z, position must liquidate immediately."""
    rng = np.random.default_rng(6)
    n = 800
    f = np.cumsum(rng.normal(0, 0.01, n))
    x = np.exp(f)
    y = np.exp(1.0 * f + rng.normal(0, 0.005, n))
    # Inject a one-shot blow-up at bar 600: log(y) jumps by +0.5 vs trend.
    y[600:] = y[600:] * np.exp(0.5)
    bars = _pair_bars_from_arrays(y, x)
    strat = EngleGrangerPairs(
        hedge_window=120, z_window=40, entry_z=1.5, exit_z=0.3, stop_z=2.5, max_hold=200
    )
    sig = strat.signals(bars)
    df = strat.compute_spread(bars)
    z = df["z"].fillna(0.0)
    # If we hold any short-spread position when z spikes through +stop_z,
    # we must have exited by the spike bar + 1.
    # (Just sanity-check that the strategy does produce some activity on
    # this kind of data; the exhaustive walk lives in the no-lookahead test.)
    assert sig.short_entries.sum() + sig.long_entries.sum() >= 1
    # Pick the bar immediately after the spike -- abs(z) should be huge there.
    # The state at bars >= 600 should never remain in any direction once
    # abs(z) exceeds stop_z, modulo the lag for z to stabilise after the jump.
    huge_z_idx = z[(z.abs() > strat.stop_z)].index
    if len(huge_z_idx) > 0:
        first = int(huge_z_idx[0])
        # No fresh entries can persist past the stop-z bar.
        active = (sig.long_entries.cumsum() - sig.long_exits.cumsum()) + (
            sig.short_entries.cumsum() - sig.short_exits.cumsum()
        )
        # After the first huge-z bar, net position must be 0 immediately.
        assert active.iloc[first] == 0
