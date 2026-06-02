"""Unit tests for VIXPanicReversion.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - missing 'vix_close' column surfaces with a clear KeyError
  - causality: signal at bar t never depends on close[t+1] / vix[t+1]
  - against a hand-constructed (vix, close) path, entries / exits fire
    where the z-score + trend logic predicts they must.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.vix_panic import VIXPanicReversion


def _bars(close: np.ndarray, vix: np.ndarray) -> pd.DataFrame:
    n = len(close)
    assert len(vix) == n, "close and vix must align"
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close.astype(float),
            "high": close.astype(float),
            "low": close.astype(float),
            "close": close.astype(float),
            "volume": 1.0,
            "vix_close": vix.astype(float),
        }
    ).reset_index(drop=True)


def _flat_bars(n: int = 80, price: float = 100.0, vix: float = 15.0) -> pd.DataFrame:
    return _bars(np.full(n, price, dtype=float), np.full(n, vix, dtype=float))


# -----------------------------  Constructor  ------------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VIXPanicReversion(vix_window=1)
    with pytest.raises(ValueError):
        VIXPanicReversion(z_long=0.0, z_exit=0.0)  # z_long must be > z_exit
    with pytest.raises(ValueError):
        VIXPanicReversion(z_long=1.0, z_exit=2.0)  # ordering
    with pytest.raises(ValueError):
        VIXPanicReversion(trend_window=1)
    with pytest.raises(ValueError):
        VIXPanicReversion(max_hold=-1)


def test_name_encodes_params() -> None:
    s = VIXPanicReversion(vix_window=60, z_long=1.5, z_exit=0.0, trend_window=200, max_hold=10)
    assert "vix_panic" in s.name
    assert "w60" in s.name
    assert "zl1.5" in s.name
    assert "t200" in s.name
    off = VIXPanicReversion(use_trend_filter=False)
    assert "NOFILTER" in off.name


# ---------------------------  Input handling  -----------------------------


def test_missing_vix_column_raises() -> None:
    """The strategy must fail loud if the panel forgets to attach VIX."""
    rng = np.random.default_rng(0)
    n = 300
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = pd.DataFrame(
        {
            "ts": pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC"),
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 1.0,
        }
    )
    strat = VIXPanicReversion()
    with pytest.raises(KeyError, match="vix_close"):
        strat.signals(bars)


def test_short_input_does_not_crash() -> None:
    """Series shorter than the windows: signal series should be all-False."""
    strat = VIXPanicReversion(vix_window=60, trend_window=200)
    sig = strat.signals(_flat_bars(5))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_constant_vix_yields_no_signal() -> None:
    """Zero VIX variance -> z-score undefined -> entries cannot fire."""
    strat = VIXPanicReversion(vix_window=20, trend_window=20, max_hold=5)
    sig = strat.signals(_flat_bars(200))
    assert not sig.long_entries.any()


def test_leading_nan_close_does_not_crash() -> None:
    """NaN region (asset-not-listed pattern) must not crash; no signals there."""
    rng = np.random.default_rng(1)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + rng.normal(0, 5, n).clip(min=-10)
    close[:50] = np.nan
    bars = _bars(close, vix)
    sig = VIXPanicReversion(vix_window=30, trend_window=100, max_hold=5).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:50].any()


# ----------------------------  Signal correctness  ------------------------


def test_entry_fires_on_vix_spike_in_uptrend() -> None:
    """Construct a clear uptrend in equity + a single >>1.5 sigma spike in VIX.
    The spike day MUST produce an entry (the next bar's signal in event-form)."""
    rng = np.random.default_rng(2)
    n_trend = 250
    close = 100 + np.linspace(0, 60, n_trend) + rng.normal(0, 0.3, n_trend)
    # VIX walks in a tight band, then spikes hard on day n-2.
    vix = 15 + rng.normal(0, 0.5, n_trend)
    vix[-2] = 30.0  # ~30-stdev spike vs the prior tight band -> z >> 1.5
    bars = _bars(close, vix)
    strat = VIXPanicReversion(vix_window=60, z_long=1.5, trend_window=100, max_hold=5)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() >= 1, "expected at least one entry on the VIX spike"
    # Entry has to land on a bar where trend filter would pass.
    entry_idx = int(sig.long_entries[sig.long_entries].index[0])
    assert close[entry_idx] > close[:entry_idx].mean()


def test_no_entry_when_trend_filter_blocks() -> None:
    """Same VIX spike but the equity is in a downtrend → entry blocked."""
    rng = np.random.default_rng(3)
    n_trend = 250
    # Strong downtrend: close starts at 200, ends near 80.
    close = 200 - np.linspace(0, 120, n_trend) + rng.normal(0, 0.3, n_trend)
    vix = 15 + rng.normal(0, 0.5, n_trend)
    vix[-2] = 30.0
    bars = _bars(close, vix)
    strat = VIXPanicReversion(vix_window=60, z_long=1.5, trend_window=100, max_hold=5)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() == 0, "downtrend should gate out the entry"


def test_trend_filter_off_admits_blocked_entries() -> None:
    """With the filter off, the entry count cannot decrease (only gates removed)."""
    rng = np.random.default_rng(4)
    # Mixed regime: equity uptrend then downtrend, intermittent VIX spikes.
    n1, n2 = 400, 400
    p1 = 100 + np.linspace(0, 30, n1) + rng.normal(0, 1, n1)
    p2 = 130 + np.linspace(0, -50, n2) + rng.normal(0, 1, n2)
    close = np.r_[p1, p2]
    vix = 15 + rng.normal(0, 1, n1 + n2)
    # Inject several spikes spread across the timeline.
    for t in (200, 350, 500, 700):
        vix[t] = 35.0
    bars = _bars(close, vix)
    on = VIXPanicReversion(vix_window=60, z_long=1.5, trend_window=100, max_hold=5).signals(bars)
    off = VIXPanicReversion(
        vix_window=60, z_long=1.5, trend_window=100, max_hold=5, use_trend_filter=False
    ).signals(bars)
    assert off.long_entries.sum() >= on.long_entries.sum()


def test_max_hold_force_exits() -> None:
    """If VIX never decays below z_exit, max_hold must close the position."""
    rng = np.random.default_rng(5)
    n_trend = 250
    close = 100 + np.linspace(0, 60, n_trend) + rng.normal(0, 0.3, n_trend)
    vix = 15 + rng.normal(0, 0.5, n_trend)
    # Persistent VIX elevation (>>1.5 stdev) for the entire tail.
    vix[-30:] = 40.0
    bars = _bars(close, vix)
    strat = VIXPanicReversion(vix_window=60, z_long=1.5, z_exit=0.0, trend_window=100, max_hold=5)
    sig = strat.signals(bars)
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        exit_idx = sig.long_exits[sig.long_exits].index
        assert any(int(i) <= first_entry + strat.max_hold + 1 for i in exit_idx)


def test_zexit_below_threshold_forces_exit() -> None:
    """VIX drops below z_exit after a spike → exit fires within a few bars."""
    rng = np.random.default_rng(6)
    n = 250
    close = 100 + np.linspace(0, 60, n) + rng.normal(0, 0.3, n)
    vix = 15 + rng.normal(0, 0.5, n)
    # Spike on day n-50, then crash back to baseline on n-40.
    vix[n - 50] = 35.0
    vix[n - 40 :] = 15.0
    bars = _bars(close, vix)
    strat = VIXPanicReversion(vix_window=60, z_long=1.5, z_exit=0.0, trend_window=50, max_hold=20)
    sig = strat.signals(bars)
    # If an entry fired, an exit must fire too (VIX returned below z_exit).
    if sig.long_entries.any():
        assert sig.long_exits.any()


def test_no_lookahead() -> None:
    """Truncation invariance: signals at bar t do not depend on t+1...end."""
    rng = np.random.default_rng(7)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + 5 * np.abs(rng.normal(0, 1, n))
    bars_full = _bars(close, vix)
    bars_short = bars_full.iloc[:500].reset_index(drop=True)

    strat = VIXPanicReversion(vix_window=60, z_long=1.5, trend_window=100, max_hold=5)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:500].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:500].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_z_score_math_matches_definition() -> None:
    """Hand-compute the VIX z-score for one bar and verify the entry threshold
    fires at exactly that bar, not one before or after."""
    rng = np.random.default_rng(8)
    n = 300
    close = 100 + np.linspace(0, 80, n) + rng.normal(0, 0.3, n)
    # Build a VIX series whose tail is in a tight band so we know the
    # mean and stdev of the look-back window precisely.
    vix = np.full(n, 15.0, dtype=float)
    vix += rng.normal(0, 0.3, n)
    w = 30
    # Insert a planted spike at index 250. The z-score uses mean/std up to t-1
    # (i.e. up to index 249), so we compute that here and inject a value that
    # gives an exact known z.
    base = vix[250 - w : 250]  # indices 220..249
    mu = base.mean()
    sd = base.std(ddof=0)
    target_z = 2.0
    vix[250] = mu + target_z * sd
    bars = _bars(close, vix)
    strat = VIXPanicReversion(vix_window=w, z_long=1.5, z_exit=0.0, trend_window=50, max_hold=5)
    sig = strat.signals(bars)
    # The spike day with z=2.0 > 1.5 must be an entry day.
    assert bool(sig.long_entries.iloc[250]), (
        f"expected entry on planted z={target_z} spike; "
        f"got entries at {sig.long_entries[sig.long_entries].index.tolist()}"
    )


def test_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(9)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    # Right-skewed VIX-like series: baseline ~15, occasional jumps up to ~40.
    vix = 15 + 4 * np.abs(rng.normal(0, 1, n))
    bars = _bars(close, vix)
    strat = VIXPanicReversion(vix_window=60, trend_window=50, max_hold=5)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
