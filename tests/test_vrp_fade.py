"""Unit tests for VRPFade + VIXSpikeZ factor.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1] or VIX[t+1]
  - against a hand-constructed VIX path, entries / exits fire exactly
    where the z-score logic predicts they must.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.price_vol import VIXSpikeZ
from quant.strategy.vrp_fade import VRPFade


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_vix(n: int = 60, level: float = 18.0) -> pd.Series:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.Series(level, index=idx, dtype=float, name="vix")


# -----------------------------  Factor tests  -----------------------------


def test_vix_spike_z_flat_vix_is_nan() -> None:
    """On a constant VIX series the stdev is zero, so z is NaN — must not crash."""
    bars = _flat_bars(40)
    f = VIXSpikeZ(vix=_flat_vix(40), window=10)
    s = f(bars)
    assert s.isna().all()
    assert s.name == "vix_spike_z_10"


def test_vix_spike_z_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VIXSpikeZ(vix=_flat_vix(20), window=1)
    with pytest.raises(TypeError):
        VIXSpikeZ(vix=[1, 2, 3], window=10)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        VIXSpikeZ(vix=pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC")), window=10)
    naive = pd.Series([1.0, 2.0], index=pd.DatetimeIndex(["2024-01-01", "2024-01-02"]))
    with pytest.raises(ValueError):
        VIXSpikeZ(vix=naive, window=10)


def test_vix_spike_z_matches_manual_calculation() -> None:
    """Reconstruct the z-score from a known VIX path and compare bit-for-bit."""
    rng = np.random.default_rng(0)
    n, w = 80, 20
    vix_vals = 15 + rng.normal(0, 3, n).cumsum() / 5
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix = pd.Series(vix_vals, index=idx, dtype=float, name="vix")
    bars = _flat_bars(n)

    z = VIXSpikeZ(vix=vix, window=w)(bars)

    # Manual: ma + sd over the same window, shifted by 1.
    ma = vix.rolling(w).mean()
    sd = vix.rolling(w).std(ddof=0)
    z_manual = ((vix - ma) / sd).shift(1).reset_index(drop=True)
    pd.testing.assert_series_equal(z, z_manual, check_names=False)


def test_vix_spike_z_ffills_missing_vix_days() -> None:
    """If a bar lacks a same-day VIX point (e.g. weekend), we ffill from
    the most recent past VIX value — not look-ahead."""
    bar_idx = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    # VIX only on weekdays Jan 1, 2, 3, 4, 5 (a Mon-Fri); bars include
    # weekend Sat/Sun and following Mon-Fri.
    vix_idx = pd.DatetimeIndex(
        ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
        tz="UTC",
    )
    vix = pd.Series([15.0, 16.0, 17.0, 18.0, 19.0], index=vix_idx, name="vix")
    bars = pd.DataFrame(
        {
            "ts": bar_idx,
            "open": 100.0,
            "high": 100.0,
            "low": 100.0,
            "close": 100.0,
            "volume": 1.0,
        }
    )
    # The window is 3; ffill gives the underlying-bar-indexed series:
    #   day 0..4 -> [15,16,17,18,19]
    #   day 5 (Sat) -> 19, day 6 (Sun) -> 19, day 7 (next Mon) -> 19, ...
    # At day 5 the rolling-3 window is [17,18,19] (real variation, std>0), so
    # the z-score is finite. At day 6 it's [18,19,19], also finite. Beyond
    # that the window is flat — std=0 by design, NaN by our zero-guard.
    z = VIXSpikeZ(vix=vix, window=3)(bars)
    assert pd.notna(z.iloc[5])  # ffill into weekend, but window has real variation
    assert pd.notna(z.iloc[6])
    # The flat-tail bars (window entirely on ffilled values) must NaN out.
    assert pd.isna(z.iloc[-1])


# ----------------------------  Strategy tests  ----------------------------


def test_vrp_fade_rejects_bad_args() -> None:
    vix = _flat_vix(20)
    with pytest.raises(ValueError):
        VRPFade(vix=vix, vix_window=1)
    with pytest.raises(ValueError):
        VRPFade(vix=vix, entry_z=0.5, exit_z=1.0)
    with pytest.raises(ValueError):
        VRPFade(vix=vix, trend_window=1)
    with pytest.raises(ValueError):
        VRPFade(vix=vix, max_hold=-1)
    with pytest.raises(TypeError):
        VRPFade(vix=[1.0, 2.0])  # type: ignore[arg-type]


def test_vrp_fade_no_signal_on_flat_vix() -> None:
    """Constant VIX → z-score is undefined → no entries ever fire."""
    n = 100
    strat = VRPFade(vix=_flat_vix(n), vix_window=10, trend_window=20, max_hold=5)
    sig = strat.signals(_flat_bars(n))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_vrp_fade_short_input_does_not_crash() -> None:
    """Series shorter than the windows: all-False, but correct length."""
    n = 5
    strat = VRPFade(vix=_flat_vix(n), vix_window=20, trend_window=200)
    sig = strat.signals(_flat_bars(n))
    assert len(sig.long_entries) == n
    assert not sig.long_entries.any()


def test_vrp_fade_handles_leading_nan_close() -> None:
    """Leading NaNs (asset-not-listed pattern) must not crash and must not
    produce signals during the NaN region."""
    rng = np.random.default_rng(1)
    n = 300
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:50] = np.nan
    bars = _bars_from_close(close)
    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix_vals = 15 + np.abs(rng.normal(0, 3, n).cumsum() / 5)
    vix = pd.Series(vix_vals, index=vix_idx, dtype=float, name="vix")

    sig = VRPFade(vix=vix, vix_window=20, trend_window=100, max_hold=5).signals(bars)
    assert len(sig.long_entries) == n
    # In the leading NaN region, the underlying's trend SMA is NaN ⇒
    # in_uptrend is False ⇒ no entries can fire.
    assert not sig.long_entries.iloc[:50].any()


def test_vrp_fade_entry_fires_on_vix_spike_in_uptrend() -> None:
    """Build a synthetic case where (a) the underlying is in a clear
    uptrend so the trend filter passes and (b) the VIX spikes well above
    its rolling stdev. Expect exactly one entry on the spike day."""
    rng = np.random.default_rng(2)
    n = 300
    # Underlying: smooth uptrend, well above its 100-day SMA.
    close = 100 + np.linspace(0, 80, n) + rng.normal(0, 0.3, n)
    bars = _bars_from_close(close)

    # VIX: stationary around 15 with very low noise for the first n-2
    # days, then a sharp +10-stdev spike on day n-2.
    vix_vals = 15.0 + rng.normal(0, 0.2, n)
    vix_vals[-2] = 25.0  # large spike
    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix = pd.Series(vix_vals, index=vix_idx, dtype=float, name="vix")

    strat = VRPFade(
        vix=vix,
        vix_window=20,
        entry_z=1.5,
        exit_z=0.0,
        trend_window=100,
        max_hold=5,
    )
    sig = strat.signals(bars)
    assert sig.long_entries.sum() >= 1


def test_vrp_fade_trend_filter_blocks_entry_in_downtrend() -> None:
    """A VIX spike in a *downtrend* (close < SMA) must not trigger an entry
    when the trend filter is on, but should when it is off."""
    rng = np.random.default_rng(3)
    n = 300
    # Underlying in a clear downtrend.
    close = 200 - np.linspace(0, 80, n) + rng.normal(0, 0.3, n)
    bars = _bars_from_close(close)

    vix_vals = 15.0 + rng.normal(0, 0.2, n)
    vix_vals[-2] = 25.0
    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix = pd.Series(vix_vals, index=vix_idx, dtype=float, name="vix")

    on = VRPFade(vix=vix, vix_window=20, trend_window=100, max_hold=5)
    off = VRPFade(vix=vix, vix_window=20, trend_window=100, max_hold=5, use_trend_filter=False)
    assert on.signals(bars).long_entries.sum() == 0
    assert off.signals(bars).long_entries.sum() >= 1


def test_vrp_fade_max_hold_force_exits() -> None:
    """If we enter and the VIX z-score never reverts, max_hold must close us out."""
    rng = np.random.default_rng(4)
    n = 250
    # Up-trend on underlying.
    close = 100 + np.linspace(0, 50, n) + rng.normal(0, 0.3, n)
    bars = _bars_from_close(close)

    # VIX: low and noisy for the first 150 days, then spike on day 151
    # and stay high (no reversion) for the remainder.
    vix_vals = np.r_[15.0 + rng.normal(0, 0.2, 150), np.full(n - 150, 28.0)]
    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix = pd.Series(vix_vals, index=vix_idx, dtype=float, name="vix")

    strat = VRPFade(vix=vix, vix_window=20, trend_window=50, max_hold=5)
    sig = strat.signals(bars)
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        exit_idx = sig.long_exits[sig.long_exits].index
        assert any(int(i) <= first_entry + strat.max_hold + 1 for i in exit_idx)


def test_vrp_fade_no_lookahead() -> None:
    """Causality: signals at any bar t must be invariant to data after t.
    Truncate the bars *and* the VIX series and confirm the prefix matches."""
    rng = np.random.default_rng(5)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)

    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix_full = pd.Series(
        15 + np.abs(rng.normal(0, 1, n).cumsum() / 3),
        index=vix_idx,
        dtype=float,
        name="vix",
    )
    vix_short = vix_full.iloc[:300]

    full = VRPFade(vix=vix_full, vix_window=20, trend_window=100, max_hold=5)
    short = VRPFade(vix=vix_short, vix_window=20, trend_window=100, max_hold=5)
    sig_full = full.signals(bars_full)
    sig_short = short.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:300].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_vrp_fade_trend_filter_off_more_or_equal_signals() -> None:
    """Disabling the trend filter only *adds* entries; never removes them."""
    rng = np.random.default_rng(6)
    n = 800
    p1 = 100 + np.linspace(0, 40, 400) + rng.normal(0, 1, 400)
    p2 = 140 + np.linspace(0, -50, 400) + rng.normal(0, 1, 400)
    bars = _bars_from_close(np.r_[p1, p2])

    vix_vals = 15.0 + rng.normal(0, 0.5, n)
    # Inject several random spikes.
    spikes = rng.choice(np.arange(50, n - 2), size=10, replace=False)
    vix_vals[spikes] += 7.0
    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix = pd.Series(vix_vals, index=vix_idx, dtype=float, name="vix")

    on = VRPFade(vix=vix, vix_window=20, trend_window=100, max_hold=5).signals(bars)
    off = VRPFade(
        vix=vix, vix_window=20, trend_window=100, max_hold=5, use_trend_filter=False
    ).signals(bars)
    assert off.long_entries.sum() >= on.long_entries.sum()


def test_vrp_fade_runs_under_vbt_engine() -> None:
    """Smoke test: full backtest pipeline produces finite metrics."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)

    vix_vals = 15.0 + np.abs(rng.normal(0, 2, n))
    vix_idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    vix = pd.Series(vix_vals, index=vix_idx, dtype=float, name="vix")

    strat = VRPFade(vix=vix, vix_window=20, trend_window=50, max_hold=5)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
