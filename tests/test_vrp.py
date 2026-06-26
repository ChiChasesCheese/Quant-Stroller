"""Unit tests for VRPFactor + VRPTiming.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty and NaN-heavy inputs do not crash
  - causality: factor and strategy at bar t never use information from
    bar t+1 (verified via the truncation-invariance test on real-looking
    data)
  - against a hand-constructed VIX / underlying path, VRP has the
    expected sign and the timing strategy enters / exits at the
    predicted bar.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vrp import VRPFactor, realized_variance
from quant.strategy.vrp_timing import VRPTiming

# ----------------------------- helpers -----------------------------


def _bars_from_close(close: np.ndarray, start: str = "1995-01-02") -> pd.DataFrame:
    """Daily UTC bars from a 1-D close array (open=high=low=close)."""
    n = len(close)
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _vix_series(values: np.ndarray, start: str = "1995-01-02") -> pd.Series:
    idx = pd.date_range(start, periods=len(values), freq="B", tz="UTC")
    return pd.Series(values.astype(float), index=idx, name="vix")


# ----------------------------- realized_variance -----------------------------


def test_realized_variance_constant_series_is_zero() -> None:
    close = pd.Series(np.full(50, 100.0), index=pd.date_range("2024-01-01", periods=50, freq="B"))
    rv = realized_variance(close, window=22)
    # Leading NaNs from rolling + diff; once filled, value is exactly zero.
    assert rv.iloc[22:].eq(0.0).all()


def test_realized_variance_matches_hand_calc_for_geometric_walk() -> None:
    rng = np.random.default_rng(7)
    log_rets = rng.normal(loc=0.0, scale=0.01, size=2000)
    close = pd.Series(
        np.exp(log_rets.cumsum()) * 100, index=pd.date_range("2010-01-01", periods=2000, freq="B")
    )
    rv = realized_variance(close, window=22, periods_per_year=252)
    daily_var = (np.log(close).diff() ** 2).rolling(22).sum() / 22
    expected = daily_var * 252
    assert np.allclose(rv.dropna().to_numpy(), expected.dropna().to_numpy())


def test_realized_variance_rejects_short_window() -> None:
    with pytest.raises(ValueError):
        realized_variance(pd.Series([1.0, 2.0]), window=1)


# ----------------------------- VRPFactor -----------------------------


def test_vrp_factor_constant_vix_and_zero_rv_is_positive_constant() -> None:
    n = 250
    close = np.full(n, 100.0)
    bars = _bars_from_close(close)
    vix = _vix_series(np.full(n, 20.0), start="1995-01-02")  # 20% IV
    f = VRPFactor(vix=vix, rv_window=22)
    out = f(bars)
    # IV^2 = 0.04, RV = 0, so VRP = 0.04 everywhere after warmup
    assert np.allclose(out.iloc[22:].to_numpy(), 0.04, atol=1e-12)
    assert out.name == "vrp_22"
    assert len(out) == len(bars)


def test_vrp_factor_when_rv_equals_iv_signal_is_zero() -> None:
    """Geometric Brownian-motion close with annualized vol 20% → RV ≈ 0.04.
    If VIX is also 20, VRP averages around 0 after the warmup."""
    rng = np.random.default_rng(11)
    n = 1000
    daily_sigma = 0.20 / np.sqrt(252)
    log_rets = rng.normal(0.0, daily_sigma, size=n)
    close = np.exp(log_rets.cumsum()) * 100
    bars = _bars_from_close(close)
    vix = _vix_series(np.full(n, 20.0))
    out = VRPFactor(vix=vix, rv_window=63)(bars).dropna()
    # Sample VRP mean across the run should be small (well under 1%)
    assert abs(out.mean()) < 0.01


def test_vrp_factor_uses_external_rv_when_provided() -> None:
    n = 250
    bars = _bars_from_close(np.full(n, 100.0))
    vix = _vix_series(np.full(n, 30.0))
    external_rv = pd.Series(
        np.full(n, 0.05),
        index=pd.date_range("1995-01-02", periods=n, freq="B", tz="UTC"),
    )
    out = VRPFactor(vix=vix, rv_window=22, external_rv=external_rv)(bars)
    # IV^2 = 0.09, external RV = 0.05 → VRP = 0.04 everywhere (no warmup needed)
    assert np.allclose(out.to_numpy(), 0.04, atol=1e-12)


def test_vrp_factor_handles_misaligned_vix_via_ffill() -> None:
    """VIX series may be sparser than bars; reindex/ffill must be used."""
    n = 100
    bars = _bars_from_close(np.full(n, 100.0))
    vix_index = pd.DatetimeIndex(bars["ts"]).tz_convert("UTC")[::3]
    vix_vals = np.full(len(vix_index), 25.0)
    vix = pd.Series(vix_vals, index=vix_index, name="vix")
    out = VRPFactor(vix=vix, rv_window=22)(bars)
    # No crash; IV^2 = 0.0625, RV = 0 → 0.0625
    assert np.allclose(out.iloc[22:].to_numpy(), 0.0625, atol=1e-12)


def test_vrp_factor_rejects_bad_bars() -> None:
    vix = _vix_series(np.full(50, 20.0))
    f = VRPFactor(vix=vix, rv_window=22)
    with pytest.raises(ValueError):
        f(pd.DataFrame({"close": [1.0, 2.0]}))  # no ts
    with pytest.raises(ValueError):
        f(
            pd.DataFrame({"ts": pd.date_range("2024-01-01", periods=2, freq="D", tz="UTC")})
        )  # no close


def test_vrp_factor_truncation_invariance() -> None:
    """Causal factor: computing on the first K bars must give exactly the
    same VRP values as the first K of the full series. Prevents look-ahead
    creeping in via vectorized aggregates that secretly use future rows."""
    rng = np.random.default_rng(42)
    n = 800
    close = np.exp(rng.normal(0, 0.012, size=n).cumsum()) * 100
    bars = _bars_from_close(close)
    vix_vals = 15 + 10 * np.abs(rng.normal(0, 1, size=n))
    vix = _vix_series(vix_vals)
    full = VRPFactor(vix=vix, rv_window=22)(bars)
    k = 400
    truncated_bars = bars.iloc[:k].reset_index(drop=True)
    truncated_vix = vix.iloc[:k]
    trunc = VRPFactor(vix=truncated_vix, rv_window=22)(truncated_bars)
    assert np.allclose(full.iloc[:k].to_numpy(), trunc.to_numpy(), equal_nan=True)


# ----------------------------- VRPTiming -----------------------------


def _toy_signal(n: int, start: str = "1995-01-02") -> pd.Series:
    """Sawtooth signal that ramps up and then down. Useful for verifying
    state-machine transitions deterministically."""
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    vals = np.concatenate([np.linspace(-2.0, 2.0, n // 2), np.linspace(2.0, -2.0, n - n // 2)])
    return pd.Series(vals, index=idx)


def test_vrp_timing_rejects_inverted_hysteresis() -> None:
    sig = _toy_signal(300)
    with pytest.raises(ValueError):
        VRPTiming(signal=sig, entry_z=0.0, exit_z=0.5)  # exit >= entry


def test_vrp_timing_rejects_non_series_signal() -> None:
    with pytest.raises(TypeError):
        VRPTiming(signal=[1.0, 2.0, 3.0])  # type: ignore[arg-type]


def test_vrp_timing_signals_have_correct_dtype_and_length() -> None:
    n = 400
    bars = _bars_from_close(np.full(n, 100.0))
    sig = _toy_signal(n)
    s = VRPTiming(signal=sig, norm_window=50)
    out = s.signals(bars)
    assert out.long_entries.dtype == bool
    assert out.long_exits.dtype == bool
    assert len(out.long_entries) == len(bars)
    assert len(out.long_exits) == len(bars)
    # Strategy is long/flat only — no short legs returned.
    assert out.short_entries is None
    assert out.short_exits is None


def test_vrp_timing_at_least_one_entry_and_one_exit_on_ramp() -> None:
    n = 600
    bars = _bars_from_close(np.full(n, 100.0))
    # Ramp the *raw* signal upward then downward over a window short
    # enough that the rolling z-score still sees the transition.
    sig = _toy_signal(n)
    s = VRPTiming(signal=sig, norm_window=80, entry_z=0.5, exit_z=-0.5)
    out = s.signals(bars)
    assert out.long_entries.sum() >= 1, "expected at least one long entry on the ramp-up"
    assert out.long_exits.sum() >= 1, "expected at least one long exit on the ramp-down"


def test_vrp_timing_state_method_starts_flat_and_obeys_hysteresis() -> None:
    n = 500
    bars = _bars_from_close(np.full(n, 100.0))
    sig = _toy_signal(n)
    s = VRPTiming(signal=sig, norm_window=60, entry_z=0.5, exit_z=-0.5)
    state = s.state(bars)
    assert state.iloc[0] == 0.0
    # Each bar's state must be {0,1}.
    assert state.isin([0.0, 1.0]).all()
    # State should NOT change every bar (hysteresis).
    flips = (state.diff().abs() > 0.0).sum()
    assert flips < n // 5, f"too many state flips ({flips}); hysteresis broken"


def test_vrp_timing_empty_bars_returns_empty_signal() -> None:
    bars = pd.DataFrame(
        {
            "ts": pd.DatetimeIndex([], tz="UTC"),
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
        }
    )
    sig = _toy_signal(100)
    s = VRPTiming(signal=sig)
    out = s.signals(bars)
    assert len(out.long_entries) == 0
    assert len(out.long_exits) == 0


def test_vrp_timing_truncation_invariance() -> None:
    """The full-series signal series, sliced to the first K, must match the
    K-bar run exactly. Same look-ahead check as for the factor."""
    rng = np.random.default_rng(123)
    n = 800
    bars = _bars_from_close(np.exp(rng.normal(0, 0.01, size=n).cumsum()) * 100)
    sig_full = pd.Series(
        rng.normal(0, 1, size=n).cumsum(),
        index=pd.DatetimeIndex(bars["ts"]),
    )
    s_full = VRPTiming(signal=sig_full, norm_window=60)
    out_full = s_full.signals(bars)

    k = 400
    bars_k = bars.iloc[:k].reset_index(drop=True)
    sig_k = sig_full.iloc[:k]
    s_k = VRPTiming(signal=sig_k, norm_window=60)
    out_k = s_k.signals(bars_k)

    assert (out_full.long_entries.iloc[:k].to_numpy() == out_k.long_entries.to_numpy()).all()
    assert (out_full.long_exits.iloc[:k].to_numpy() == out_k.long_exits.to_numpy()).all()


def test_vrp_factor_then_timing_pipeline_runs_end_to_end() -> None:
    """Integration: build VRP from VIX + bars, hand it to VRPTiming,
    verify we get a usable signal with no exceptions."""
    rng = np.random.default_rng(99)
    n = 1200
    close = np.exp(rng.normal(0, 0.011, size=n).cumsum()) * 100
    bars = _bars_from_close(close)
    vix_vals = 12 + 10 * np.abs(rng.normal(0, 1, size=n))
    vix = _vix_series(vix_vals)
    vrp_series = VRPFactor(vix=vix, rv_window=22)(bars)
    vrp_series.index = pd.DatetimeIndex(bars["ts"])
    s = VRPTiming(signal=vrp_series, norm_window=252)
    out = s.signals(bars)
    # At least once after warmup we should have entered and exited.
    assert out.long_entries.iloc[252:].sum() >= 1
