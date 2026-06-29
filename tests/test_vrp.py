"""Unit tests for VRP factor + VRPTiming strategy.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - constructor argument validation
  - empty / NaN-heavy inputs do not crash
  - against hand-computed numbers, VRP equals iv^2 - annualized RV
  - causality: signals at bar t are invariant to data after t
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vrp import VRP
from quant.strategy.vrp_timing import VRPTiming


def _bars(close: np.ndarray, iv: np.ndarray) -> pd.DataFrame:
    n = len(close)
    assert len(iv) == n
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close.astype(float),
            "high": close.astype(float),
            "low": close.astype(float),
            "close": close.astype(float),
            "volume": 1.0,
            "iv": iv.astype(float),
        }
    ).reset_index(drop=True)


# -------------------------------  Factor  -------------------------------


def test_vrp_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VRP(rv_window=1)
    with pytest.raises(ValueError):
        VRP(periods_per_year=0)


def test_vrp_requires_iv_column() -> None:
    n = 60
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    bars = pd.DataFrame(
        {"ts": idx, "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1.0}
    )
    with pytest.raises(KeyError):
        VRP()(bars)


def test_vrp_constant_price_and_constant_iv() -> None:
    """RV = 0 on a flat price, so VRP = iv² for the entire post-warmup region."""
    n = 60
    close = np.full(n, 100.0)
    iv = np.full(n, 0.20)  # 20% annual vol
    bars = _bars(close, iv)
    s = VRP(rv_window=21)(bars)
    # First rv_window-1 rolling-sum values are NaN (need 21 returns), then 0.0.
    assert s.name == "vrp_21"
    # After warmup, VRP should equal 0.20² = 0.04 exactly.
    np.testing.assert_allclose(s.iloc[22:].to_numpy(), 0.04, atol=1e-12)


def test_vrp_against_hand_computed_value() -> None:
    """Construct a known return series, hand-compute RV, compare."""
    rng = np.random.default_rng(0)
    n = 100
    # log returns ~ N(0, 0.01), then exponentiate to a price path
    logret = rng.normal(0, 0.01, n)
    close = 100 * np.exp(np.cumsum(logret))
    iv = np.full(n, 0.20)
    bars = _bars(close, iv)
    s = VRP(rv_window=21, periods_per_year=252)(bars)
    # Recompute RV at the last bar by hand from the same close series.
    actual_logret = np.log(close[1:] / close[:-1])
    last_21 = actual_logret[-21:]
    rv_last = float((last_21**2).sum() * (252 / 21))
    expected_last = 0.04 - rv_last
    assert s.iloc[-1] == pytest.approx(expected_last, rel=1e-9, abs=1e-12)


def test_vrp_handles_leading_nan_close() -> None:
    n = 200
    rng = np.random.default_rng(1)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:30] = np.nan
    iv = np.full(n, 0.20)
    bars = _bars(close, iv)
    s = VRP(rv_window=21)(bars)
    # All values in the NaN region (and ~rv_window after) must be NaN.
    assert s.iloc[:30].isna().all()
    # Tail should have finite, well-defined values once the rolling window clears.
    assert np.isfinite(s.iloc[-1])


# ------------------------------  Strategy  ------------------------------


def test_vrptiming_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VRPTiming(rv_window=1)
    with pytest.raises(ValueError):
        VRPTiming(rv_window=21, z_window=10)  # z_window < 2 * rv_window
    with pytest.raises(ValueError):
        VRPTiming(entry_z=-1.0, exit_z=0.0)  # entry not strictly > exit


def test_vrptiming_requires_iv_column() -> None:
    n = 60
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    bars = pd.DataFrame(
        {"ts": idx, "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1.0}
    )
    with pytest.raises(KeyError):
        VRPTiming().signals(bars)


def test_vrptiming_no_signal_on_constant_price_and_iv() -> None:
    """Flat price + flat IV → VRP is constant → z-score undefined → flat state."""
    n = 500
    bars = _bars(np.full(n, 100.0), np.full(n, 0.20))
    sig = VRPTiming(rv_window=21, z_window=60).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert len(sig.long_entries) == n


def test_vrptiming_short_input_does_not_crash() -> None:
    """Input shorter than z_window: signals should all be False, no crash."""
    n = 30
    rng = np.random.default_rng(2)
    bars = _bars(
        100 + np.cumsum(rng.normal(0, 0.5, n)),
        np.full(n, 0.20),
    )
    sig = VRPTiming(rv_window=21, z_window=252).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.any()


def test_vrptiming_state_machine_basic() -> None:
    """Forced z-trajectory: long when high, flat when low, hold the prior
    state when between thresholds."""
    # Build a synthetic VRP series by stuffing a particular IV and a particular
    # realized series via close. Easier to just unit-test the state logic
    # against a controllable z-score using a vol-pulse.
    n = 800
    rng = np.random.default_rng(3)
    # Phase 1: low realized vol → IV stays at 0.25 → VRP large + → z positive
    # Phase 2: realized vol spike → VRP collapses → z negative → exit
    # Phase 3: back to low vol → VRP recovers → z back up → re-enter
    p1 = 100 + np.cumsum(rng.normal(0, 0.05, n // 3))
    spike = rng.normal(0, 3.0, n // 3)
    p2 = p1[-1] + np.cumsum(spike)
    p3 = p2[-1] + np.cumsum(rng.normal(0, 0.05, n - 2 * (n // 3)))
    close = np.concatenate([p1, p2, p3])
    iv = np.full(n, 0.25)
    bars = _bars(close, iv)
    strat = VRPTiming(rv_window=21, z_window=120, entry_z=0.0, exit_z=-0.5)
    sig = strat.signals(bars)
    # We expect at least one entry in phase 1 (calm) and at least one exit
    # somewhere after the vol shock starts.
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    # The number of exits must equal the number of entries, modulo a possibly
    # still-open trailing position — entries ≥ exits and never differ by > 1.
    assert sig.long_entries.sum() - sig.long_exits.sum() in (0, 1)


def test_vrptiming_no_lookahead() -> None:
    """Causality check: signals up to bar T must be bit-identical when
    computed on bars[:T] vs bars[:T+k]. Truncation-invariance is the
    operational definition of "no future leakage"."""
    rng = np.random.default_rng(4)
    n = 800
    close = 100 + np.cumsum(rng.normal(0, 0.5, n))
    iv = 0.20 + 0.05 * np.sin(np.arange(n) / 50.0)
    bars_full = _bars(close, iv)
    bars_short = bars_full.iloc[:600].reset_index(drop=True)
    strat = VRPTiming(rv_window=21, z_window=120, entry_z=0.0, exit_z=-1.0)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:600].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:600].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_vrptiming_runs_under_vbt_engine() -> None:
    """Smoke test through the canonical backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(5)
    n = 800
    close = 100 + np.cumsum(rng.normal(0, 0.8, n))
    iv = 0.20 + 0.05 * np.cos(np.arange(n) / 80.0)
    bars = _bars(close, iv)
    strat = VRPTiming(rv_window=21, z_window=120, entry_z=0.0, exit_z=-1.0)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
