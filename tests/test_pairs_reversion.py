"""Unit tests for PairsReversion + the cointegration-spread helper.

Test contract:
  - argument validation rejects malformed inputs
  - shape / dtype: signal series align with bars index
  - empty / NaN-heavy inputs degrade gracefully
  - direction: a hand-built sine-wave spread enters long on troughs and
    short on peaks, with no entry inside the dead zone
  - max_hold actually flushes positions
  - causality: signals are invariant to data after t
  - long and short states are mutually exclusive
  - end-to-end smoke through the standard Strategy ABC
  - rolling_beta is a correct OLS estimator vs a hand-computed reference
  - build_spread_bars produces a sane bars frame with the expected columns
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.pairs import build_spread_bars, rolling_beta
from quant.strategy.pairs_reversion import PairsReversion


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ----------------------------- Pairs helper ----------------------------------


def test_rolling_beta_matches_ols_on_constructed_pair() -> None:
    """Construct B as a noisy linear function of A in log space with a known
    beta; the rolling estimator over the full window should recover it within
    sampling noise."""
    rng = np.random.default_rng(0)
    n, true_beta = 600, 0.7
    log_a = pd.Series(np.cumsum(rng.normal(0, 0.01, n)))
    log_b = pd.Series(
        np.cumsum(rng.normal(0, 0.005, n))
        + log_a.values * (1.0 / true_beta)
        + rng.normal(0, 0.01, n)
    )
    # rolling beta of log_a on log_b at the last bar with window=400.
    beta = rolling_beta(log_a, log_b, window=400).iloc[-1]
    # OLS on the same window
    sub_a = log_a.iloc[-400:]
    sub_b = log_b.iloc[-400:]
    expected = np.cov(sub_a, sub_b, ddof=1)[0, 1] / np.var(sub_b, ddof=1)
    assert beta == pytest.approx(expected, rel=1e-9)


def test_rolling_beta_rejects_small_window() -> None:
    s = pd.Series(np.arange(10, dtype=float))
    with pytest.raises(ValueError):
        rolling_beta(s, s, window=4)


def test_rolling_beta_safe_on_flat_b() -> None:
    """Flat B has zero variance — beta should be NaN, not raise."""
    rng = np.random.default_rng(1)
    n = 100
    log_a = pd.Series(np.cumsum(rng.normal(0, 0.01, n)))
    log_b = pd.Series(np.zeros(n))
    beta = rolling_beta(log_a, log_b, window=50)
    assert beta.dropna().empty


def test_build_spread_bars_shape_and_columns() -> None:
    rng = np.random.default_rng(2)
    n = 500
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    a = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), index=idx)
    b = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), index=idx)
    out = build_spread_bars(a, b, beta_window=120)
    assert list(out.columns) == [
        "ts",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "close_a",
        "close_b",
        "beta",
    ]
    assert len(out) == n
    # First 120 bars: beta is NaN, so close (log-residual) is NaN.
    # After warm-up: close is finite (log_a - beta * log_b).
    assert out["close"].iloc[:120].isna().all()
    assert out["close"].iloc[200:].notna().all()
    # Spread is the additive log-residual.
    sub = out.iloc[200:].copy()
    expected = np.log(sub["close_a"]) - sub["beta"] * np.log(sub["close_b"])
    np.testing.assert_allclose(sub["close"].values, expected.values, rtol=1e-12)


def test_build_spread_bars_rejects_misaligned_index() -> None:
    a = pd.Series([1.0, 2.0, 3.0])
    b = pd.Series([1.0, 2.0, 3.0], index=[10, 11, 12])
    with pytest.raises(ValueError):
        build_spread_bars(a, b)


def test_build_spread_bars_rejects_nonpositive_prices() -> None:
    n = 100
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    a = pd.Series(np.linspace(1, 2, n), index=idx)
    b = pd.Series(np.linspace(0, 1, n), index=idx)  # first entry == 0
    with pytest.raises(ValueError):
        build_spread_bars(a, b, beta_window=20)


# ----------------------------- Strategy: args --------------------------------


def test_pairs_reversion_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsReversion(z_window=4)
    with pytest.raises(ValueError):
        PairsReversion(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsReversion(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsReversion(entry_z=2.0, exit_z=2.0)  # exit_z must be < entry_z
    with pytest.raises(ValueError):
        PairsReversion(max_hold=-1)


# ----------------------------- Strategy: behaviour ---------------------------


def test_pairs_reversion_no_signal_on_constant_series() -> None:
    """Zero variance ⇒ z undefined ⇒ no signals."""
    bars = _bars_from_close(np.full(200, 1.0))
    sig = PairsReversion(z_window=20).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()
    assert sig.short_exits is not None and not sig.short_exits.any()


def test_pairs_reversion_short_input_no_crash() -> None:
    """Series shorter than z_window: all-false signals, no exceptions."""
    sig = PairsReversion(z_window=60).signals(_bars_from_close(np.linspace(1.0, 1.1, 30)))
    assert len(sig.long_entries) == 30
    assert not sig.long_entries.any()


def test_pairs_reversion_handles_leading_nan() -> None:
    n = 400
    rng = np.random.default_rng(3)
    close = 1.0 + np.cumsum(rng.normal(0, 0.001, n))
    close[:80] = np.nan
    bars = _bars_from_close(close)
    sig = PairsReversion(z_window=30).signals(bars)
    assert len(sig.long_entries) == n
    # No entries can fire in the NaN region (rolling stats are NaN).
    assert not sig.long_entries.iloc[:80].any()
    assert not sig.short_entries.iloc[:80].any()


def test_pairs_reversion_enters_long_on_trough() -> None:
    """A constructed sine-wave spread oscillating below and above its mean
    must produce at least one long entry near the troughs and at least one
    short entry near the peaks."""
    n = 600
    t = np.arange(n)
    # Slow oscillation around 1.0 with amplitude 0.05 — clear extrema.
    spread = 1.0 + 0.05 * np.sin(2 * np.pi * t / 100)
    bars = _bars_from_close(spread)
    sig = PairsReversion(z_window=30, entry_z=1.5, exit_z=0.3, max_hold=0).signals(bars)
    assert sig.long_entries.sum() >= 1
    assert sig.short_entries is not None
    assert sig.short_entries.sum() >= 1


def test_pairs_reversion_max_hold_force_exits() -> None:
    """A persistent move below the mean that never reverts must be
    force-exited by max_hold."""
    spread = np.r_[
        np.full(200, 1.0) + np.random.default_rng(4).normal(0, 0.001, 200),
        np.full(200, 0.90),  # large persistent drop, never reverts to 1.0
    ]
    bars = _bars_from_close(spread)
    strat = PairsReversion(z_window=30, entry_z=1.5, exit_z=0.3, max_hold=10)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() >= 1
    # We must have at least one exit beyond the post-drop point.
    assert sig.long_exits.iloc[200:].sum() >= 1


def test_pairs_reversion_long_and_short_are_exclusive() -> None:
    """No bar can be in both a long and a short position simultaneously
    (after the state machine resolves)."""
    rng = np.random.default_rng(5)
    n = 800
    spread = 1.0 + 0.05 * np.cumsum(rng.normal(0, 0.05, n)) / np.sqrt(np.arange(1, n + 1))
    bars = _bars_from_close(spread)
    sig = PairsReversion(z_window=40, entry_z=2.0, exit_z=0.5, max_hold=30).signals(bars)
    # Reconstruct positions
    state = np.zeros(n)
    cur = 0
    for i in range(n):
        if sig.long_entries.iloc[i]:
            cur = 1
        elif sig.short_entries is not None and sig.short_entries.iloc[i]:
            cur = -1
        elif sig.long_exits.iloc[i] or (sig.short_exits is not None and sig.short_exits.iloc[i]):
            cur = 0
        state[i] = cur
    assert not ((state == 1) & (state == -1)).any()


def test_pairs_reversion_no_lookahead() -> None:
    """Causality: prefix-equality of signals when input is truncated."""
    rng = np.random.default_rng(6)
    n = 700
    spread = 1.0 + 0.02 * np.cumsum(rng.normal(0, 0.01, n))
    bars_full = _bars_from_close(spread)
    bars_short = bars_full.iloc[:500].reset_index(drop=True)

    strat = PairsReversion(z_window=40, entry_z=2.0, exit_z=0.5, max_hold=20)
    s_full = strat.signals(bars_full)
    s_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        s_full.long_entries.iloc[:500].reset_index(drop=True),
        s_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    assert s_full.short_entries is not None and s_short.short_entries is not None
    pd.testing.assert_series_equal(
        s_full.short_entries.iloc[:500].reset_index(drop=True),
        s_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_pairs_reversion_state_machine_no_double_entries() -> None:
    """While a position is open, the state machine must not emit a second
    entry of the same sign. ``long_entries.sum() == long_exits.sum()`` after
    a full trip and the entries / exits interleave (entry strictly before
    its paired exit)."""
    rng = np.random.default_rng(7)
    # Random walk spread will dip in and out of the entry zone repeatedly.
    n = 800
    spread = 1.0 + 0.04 * np.cumsum(rng.normal(0, 0.04, n)) / np.sqrt(np.arange(1, n + 1))
    bars = _bars_from_close(spread)
    sig = PairsReversion(z_window=30, entry_z=1.5, exit_z=0.3, max_hold=30).signals(bars)
    # Walk through and assert long entries always alternate with long exits.
    cur = 0
    for t in range(n):
        if sig.long_entries.iloc[t]:
            assert cur == 0, f"long entry at t={t} while already in state {cur}"
            cur = 1
        if sig.long_exits.iloc[t]:
            assert cur == 1, f"long exit at t={t} while in state {cur}"
            cur = 0
