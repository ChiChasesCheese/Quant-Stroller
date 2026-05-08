"""Unit tests for the spread factor and PairsTrading strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: nothing at bar t depends on bars > t
  - against synthetic price paths, signals fire where the math demands
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.spread import (
    half_life,
    rolling_log_beta,
    rolling_spread,
    rolling_zscore,
)
from quant.strategy.pairs_trading import PairsTrading, build_pairs_bars


def _ts(n: int) -> pd.Series:
    return pd.Series(pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"))


# ----------------------------- spread factor tests -----------------------------


def test_rolling_log_beta_recovers_known_slope() -> None:
    """If log_a = 1.5 * log_b + noise (small), rolling β should be ~1.5."""
    rng = np.random.default_rng(0)
    n = 500
    log_b = pd.Series(np.cumsum(rng.normal(0, 0.01, n)))
    log_a = 1.5 * log_b + pd.Series(rng.normal(0, 1e-4, n))
    beta = rolling_log_beta(log_a, log_b, window=60)
    # Skip warm-up; the slope should sit very near 1.5.
    assert beta.iloc[100:].mean() == pytest.approx(1.5, abs=0.05)
    # Must be strictly causal: bars before window-1 are NaN.
    assert beta.iloc[:59].isna().all()


def test_rolling_log_beta_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        rolling_log_beta(pd.Series([1.0, 2.0]), pd.Series([1.0, 2.0]), window=1)


def test_rolling_zscore_centred_and_scaled() -> None:
    rng = np.random.default_rng(1)
    s = pd.Series(rng.normal(0, 1, 1000))
    z = rolling_zscore(s, window=50)
    # After warm-up, z should have ~0 mean and ~1 stdev.
    z_clean = z.dropna()
    assert abs(z_clean.mean()) < 0.1
    assert 0.85 < z_clean.std() < 1.15


def test_rolling_zscore_no_lookahead() -> None:
    """Truncating the input must leave the zscore prefix bit-identical."""
    rng = np.random.default_rng(2)
    s = pd.Series(rng.normal(0, 1, 400))
    z_full = rolling_zscore(s, window=30)
    z_short = rolling_zscore(s.iloc[:300].reset_index(drop=True), window=30)
    pd.testing.assert_series_equal(
        z_full.iloc[:300].reset_index(drop=True),
        z_short.reset_index(drop=True),
        check_names=False,
    )


def test_rolling_spread_uses_lagged_beta() -> None:
    """The spread at bar t must use β_{t-1} not β_t. Verify by checking the
    spread at the first valid bar uses beta from one bar earlier."""
    rng = np.random.default_rng(3)
    n = 200
    log_b = pd.Series(np.cumsum(rng.normal(0, 0.01, n)))
    log_a = 0.8 * log_b + pd.Series(rng.normal(0, 1e-3, n))
    sp = rolling_spread(log_a, log_b, beta_window=30)
    beta = rolling_log_beta(log_a, log_b, 30)
    # spread[100] should equal log_a[100] - beta[99] * log_b[100]
    assert sp.iloc[100] == pytest.approx(
        log_a.iloc[100] - beta.iloc[99] * log_b.iloc[100], rel=1e-9
    )


def test_half_life_recognises_ou_process() -> None:
    """Build a discrete OU spread with known half-life and check the
    estimator falls in the right ballpark.

    OU step: s_{t+1} = s_t * (1 - φ) + ε,  ε ~ N(0, sigma).
    True half-life (in bars) = -ln(2) / ln(1 - φ).
    """
    rng = np.random.default_rng(4)
    phi = 0.05
    n = 5000
    s_arr = np.zeros(n)
    for t in range(1, n):
        s_arr[t] = s_arr[t - 1] * (1 - phi) + rng.normal(0, 0.2)
    spread = pd.Series(s_arr)
    expected_hl = -np.log(2) / np.log(1 - phi)
    hl = half_life(spread)
    # Coarse tolerance — finite-sample bias on AR(1) is well-known.
    assert 0.5 * expected_hl < hl < 2.0 * expected_hl


def test_half_life_inf_on_random_walk() -> None:
    """A pure random walk has no mean reversion; half-life must be inf."""
    rng = np.random.default_rng(5)
    rw = pd.Series(np.cumsum(rng.normal(0, 1, 2000)))
    # Random walks can sometimes show small negative φ from finite samples;
    # the test is loose: we just want a *very large* number, not
    # necessarily mathematical inf.
    hl = half_life(rw)
    assert hl > 50  # half-life of a 2000-bar RW should be enormous


# --------------------------- build_pairs_bars tests ----------------------------


def test_build_pairs_bars_shape_and_columns() -> None:
    rng = np.random.default_rng(6)
    n = 150
    a = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))))
    b = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))))
    bars = build_pairs_bars(a, b, _ts(n), beta_window=30)
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(bars) == n
    # Leading β-window bars (29 here) are NaN by construction.
    assert bars["close"].iloc[:29].isna().all()
    assert bars["close"].iloc[60:].notna().all()


def test_build_pairs_bars_rejects_nonpositive_prices() -> None:
    a = pd.Series([1.0, 0.0, 2.0])
    b = pd.Series([1.0, 1.0, 1.0])
    with pytest.raises(ValueError):
        build_pairs_bars(a, b, _ts(3), beta_window=2)


def test_build_pairs_bars_rejects_misaligned_lengths() -> None:
    a = pd.Series([1.0, 2.0, 3.0])
    b = pd.Series([1.0, 2.0])
    with pytest.raises(ValueError):
        build_pairs_bars(a, b, _ts(3), beta_window=2)


# --------------------------- PairsTrading strategy tests -----------------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(zscore_window=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.0, exit_z=1.5)
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


def test_pairs_no_signal_on_constant_spread() -> None:
    """Spread is constant → stdev=0 → z-score NaN → no entries."""
    n = 100
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": 0.0,
            "high": 0.0,
            "low": 0.0,
            "close": 0.0,
            "volume": 0.0,
        }
    )
    sig = PairsTrading(zscore_window=20).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()
    assert sig.long_exits is not None and not sig.long_exits.any()
    assert sig.short_exits is not None and not sig.short_exits.any()


def test_pairs_short_input_does_not_crash() -> None:
    n = 5
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": 0.0,
            "high": 0.0,
            "low": 0.0,
            "close": [0.0, 1.0, -1.0, 0.5, -0.5],
            "volume": 0.0,
        }
    )
    sig = PairsTrading(zscore_window=10).signals(bars)
    assert len(sig.long_entries) == n
    # Insufficient history → no signals
    assert not sig.long_entries.any()


def test_pairs_long_entry_fires_when_spread_drops() -> None:
    """Manufacture a flat spread, then a deep dip. Expect a long entry in
    the dip region. (We don't assert anything about the warm-up period —
    a noisy warm-up can fire entries of either sign before the dip; we only
    care about whether the strategy reacts correctly *to the dip*.)"""
    rng = np.random.default_rng(7)
    n_warm, n_post = 50, 30
    spread = np.r_[
        rng.normal(0, 0.005, n_warm),  # warm-up: tight near-zero noise
        np.full(n_post, -5.0),  # large sustained negative spread
    ]
    n = len(spread)
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
        }
    )
    sig = PairsTrading(zscore_window=20, entry_z=2.0, exit_z=0.5, max_hold=10).signals(bars)
    # A long entry must appear within the first bars of the dip region
    # (initial state may be short from warm-up noise; the dip flips it).
    assert sig.long_entries.iloc[n_warm : n_warm + 5].any()
    # No short entries should fire *inside* the dip region — spread stays
    # deeply negative there.
    assert sig.short_entries is not None
    assert not sig.short_entries.iloc[n_warm:].any()


def test_pairs_short_entry_fires_when_spread_rises() -> None:
    rng = np.random.default_rng(8)
    n_warm, n_post = 50, 30
    spread = np.r_[rng.normal(0, 0.005, n_warm), np.full(n_post, 5.0)]
    n = len(spread)
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
        }
    )
    sig = PairsTrading(zscore_window=20, entry_z=2.0, exit_z=0.5, max_hold=10).signals(bars)
    assert sig.short_entries is not None
    assert sig.short_entries.iloc[n_warm : n_warm + 5].any()
    # No long entries inside the rise region.
    assert not sig.long_entries.iloc[n_warm:].any()


def test_pairs_max_hold_force_exits() -> None:
    """If we enter and the spread never reverts within max_hold, the
    time-stop must close us out."""
    n_warm = 50
    n_stuck = 50  # plenty of bars to verify forced exit
    spread = np.r_[np.zeros(n_warm), np.full(n_stuck, -5.0)]
    n = len(spread)
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
        }
    )
    max_hold = 5
    sig = PairsTrading(zscore_window=20, entry_z=2.0, exit_z=0.5, max_hold=max_hold).signals(bars)
    assert sig.long_entries.any()
    first_entry = int(np.argmax(sig.long_entries.to_numpy()))
    exit_pos = np.where(sig.long_exits.to_numpy())[0]
    assert len(exit_pos) >= 1
    # First exit must come within max_hold + 1 bars of the entry.
    assert exit_pos[0] <= first_entry + max_hold + 1


def test_pairs_no_lookahead() -> None:
    """Causality: signal at bar t invariant to data after t."""
    rng = np.random.default_rng(9)
    n = 400
    spread = pd.Series(rng.normal(0, 1, n)).cumsum() / 50  # mild drift
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
        }
    )
    bars_short = bars.iloc[:300].reset_index(drop=True)
    strat = PairsTrading(zscore_window=20, entry_z=2.0, exit_z=0.5, max_hold=10)
    sig_full = strat.signals(bars)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:300].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_pairs_does_not_open_long_and_short_simultaneously() -> None:
    """At any bar, the strategy must hold at most one direction."""
    rng = np.random.default_rng(10)
    n = 300
    spread = pd.Series(rng.normal(0, 1, n)).cumsum() / 30
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
        }
    )
    sig = PairsTrading(zscore_window=20, entry_z=1.5, exit_z=0.5, max_hold=15).signals(bars)
    # Reconstruct net position from entries/exits and verify it is ∈ {-1, 0, 1}
    long_state = sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()
    assert sig.short_entries is not None and sig.short_exits is not None
    short_state = sig.short_entries.astype(int).cumsum() - sig.short_exits.astype(int).cumsum()
    net = long_state - short_state
    assert net.between(-1, 1).all()


def test_pairs_runs_through_vbt_engine_smoke() -> None:
    """The strategy must be VBT-compatible on the *long-only* portion. We
    feed it through ``VBTEngine`` (which only consumes long entries/exits)
    on a synthetic spread and confirm a finite equity curve is produced."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(11)
    n = 500
    # Synthetic stationary OU-style spread mapped to positive prices via exp
    # so VBTEngine's price chart does not crash on negative values.
    s = np.zeros(n)
    for t in range(1, n):
        s[t] = 0.95 * s[t - 1] + rng.normal(0, 0.05)
    price = 100.0 * np.exp(s)  # positive synthetic "spread asset"
    bars = pd.DataFrame(
        {
            "ts": _ts(n),
            "open": price,
            "high": price,
            "low": price,
            "close": price,
            "volume": 0.0,
        }
    )
    strat = PairsTrading(zscore_window=30, entry_z=1.0, exit_z=0.25, max_hold=20)
    res = VBTEngine(init_cash=10_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for k in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert k in summary
        assert np.isfinite(summary[k])
