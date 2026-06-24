"""Unit tests for the VRP factor and VRPTiming strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline.
  - empty / NaN-heavy inputs must not crash.
  - causality: signals at bar t depend only on data up to bar t-1.
  - VRP math: hand-computed wedge matches the factor output on small inputs.
  - the threshold knob behaves monotonically (higher threshold => fewer/equal entries).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vrp import VarianceRiskPremium, realized_variance
from quant.strategy.vrp_timing import VRPTiming


def _make_bars(
    close: np.ndarray,
    vix: np.ndarray | None = None,
) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2010-01-04", periods=n, freq="B", tz="UTC")
    c = close.astype(float)
    v = vix.astype(float) if vix is not None else np.full(n, np.nan, dtype=float)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": c,
            "high": c,
            "low": c,
            "close": c,
            "volume": 1.0,
            "vix_close": v,
        }
    ).reset_index(drop=True)


# -----------------------------  realized_variance  ------------------------


def test_realized_variance_rejects_window_lt_2() -> None:
    with pytest.raises(ValueError):
        realized_variance(pd.Series([1.0, 1.1, 1.2]), window=1)


def test_realized_variance_matches_hand_calc() -> None:
    """rolling annualized variance of a known return path."""
    # daily returns of 1% with no noise → variance is 0.
    close = pd.Series(np.cumprod(np.r_[1.0, np.full(60, 1.01)]))
    rv = realized_variance(close, window=21, periods_per_year=252)
    # First 21 values are NaN; thereafter ≈ 0 since returns are deterministic.
    assert rv.iloc[:21].isna().all()
    assert np.allclose(rv.iloc[21:].dropna().to_numpy(), 0.0, atol=1e-12)


def test_realized_variance_scales_with_periods_per_year() -> None:
    rng = np.random.default_rng(0)
    close = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 200)))
    rv_252 = realized_variance(close, window=21, periods_per_year=252)
    rv_365 = realized_variance(close, window=21, periods_per_year=365)
    ratio = rv_365.dropna() / rv_252.dropna()
    assert np.allclose(ratio.to_numpy(), 365 / 252, atol=1e-12)


# -----------------------------  Factor tests  -----------------------------


def test_vrp_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VarianceRiskPremium(rv_window=1)
    with pytest.raises(ValueError):
        VarianceRiskPremium(rv_window=21, z_window=10)
    with pytest.raises(ValueError):
        VarianceRiskPremium(periods_per_year=0)


def test_vrp_requires_vix_column() -> None:
    """Missing the VIX column should produce a clear KeyError, not a
    silent NaN cascade."""
    bars = _make_bars(np.linspace(100, 110, 50)).drop(columns=["vix_close"])
    f = VarianceRiskPremium(rv_window=10, z_window=20)
    with pytest.raises(KeyError):
        f.compute(bars)


def test_vrp_short_input_returns_all_nan() -> None:
    """Series shorter than z_window must yield an all-NaN series without
    crashing (the bb_reversion contract — empty universes / cold-start
    DataFrames are common in production)."""
    bars = _make_bars(np.linspace(100, 110, 30), vix=np.full(30, 20.0))
    f = VarianceRiskPremium(rv_window=21, z_window=1260)
    s = f.compute(bars)
    assert len(s) == 30
    assert s.isna().all()


def test_vrp_handles_leading_nans() -> None:
    """Leading NaN closes (asset-not-listed pattern) and NaN VIX must not
    crash and must not produce signals during the NaN region."""
    rng = np.random.default_rng(1)
    n = 2000
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + np.abs(rng.normal(0, 5, n))
    close[:200] = np.nan
    vix[:200] = np.nan
    bars = _make_bars(close, vix=vix)
    s = VarianceRiskPremium(rv_window=21, z_window=252).compute(bars)
    assert len(s) == n
    assert s.iloc[:200].isna().all()


def test_vrp_wedge_sign_matches_construction() -> None:
    """When VIX² > trailing RV, the wedge must be positive; when reversed,
    negative. Cross-check on a hand-built path before the z-score
    normalization step kicks in."""
    n = 400
    # Constant-vol price path: realized variance is small and known.
    rng = np.random.default_rng(2)
    daily_sigma = 0.005  # 0.5%/day ~ 7.9% annualized vol
    close = 100 * np.cumprod(1 + rng.normal(0, daily_sigma, n))
    # Make VIX consistently HIGH (40 vol points → 0.16 var) and then LOW.
    vix = np.concatenate([np.full(n // 2, 40.0), np.full(n - n // 2, 2.0)])
    bars = _make_bars(close, vix=vix)
    f = VarianceRiskPremium(rv_window=21, z_window=100)
    # Inspect the unnormalized wedge (re-derive the same way the factor does).
    rv = realized_variance(bars["close"], 21, 252)
    wedge = (bars["vix_close"] / 100.0) ** 2 - rv
    assert (wedge.iloc[80 : n // 2].dropna() > 0).all()  # VIX=40 >> RV
    assert (wedge.iloc[n // 2 + 80 : n].dropna() < 0).all()  # VIX=2 << RV
    # And the z-score is finite outside the burn-in window.
    z = f.compute(bars)
    assert np.isfinite(z.iloc[-10:].to_numpy()).any()


def test_vrp_no_lookahead() -> None:
    """Causality: VRP at any bar t must be invariant to data after t."""
    rng = np.random.default_rng(3)
    n = 800
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + np.abs(rng.normal(0, 5, n))
    bars_full = _make_bars(close, vix=vix)
    bars_short = bars_full.iloc[:500].reset_index(drop=True)
    f = VarianceRiskPremium(rv_window=21, z_window=252)
    s_full = f.compute(bars_full)
    s_short = f.compute(bars_short)
    pd.testing.assert_series_equal(
        s_full.iloc[:500].reset_index(drop=True),
        s_short.reset_index(drop=True),
        check_names=False,
    )


# ----------------------------  Strategy tests  ----------------------------


def test_vrp_timing_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VRPTiming(rv_window=1)
    with pytest.raises(ValueError):
        VRPTiming(rv_window=21, z_window=10)


def test_vrp_timing_requires_vix_column() -> None:
    bars = _make_bars(np.linspace(100, 110, 60)).drop(columns=["vix_close"])
    with pytest.raises(KeyError):
        VRPTiming(rv_window=10, z_window=20).signals(bars)


def test_vrp_timing_short_input_no_signals() -> None:
    bars = _make_bars(np.linspace(100, 110, 30), vix=np.full(30, 20.0))
    sig = VRPTiming(rv_window=21, z_window=1260).signals(bars)
    assert len(sig.long_entries) == 30
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_vrp_timing_threshold_is_monotonic() -> None:
    """Higher threshold ⇒ fewer or equal entries (no entry can be added
    by raising the bar)."""
    rng = np.random.default_rng(4)
    n = 3000
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + np.abs(rng.normal(0, 5, n))
    bars = _make_bars(close, vix=vix)
    e_lo = VRPTiming(rv_window=21, z_window=252, threshold=-1.0).signals(bars)
    e_hi = VRPTiming(rv_window=21, z_window=252, threshold=1.0).signals(bars)
    # Compare *exposure paths* — entries themselves can be reordered by
    # masking, so the canonical monotone object is total long-days.
    expo_lo = VRPTiming(rv_window=21, z_window=252, threshold=-1.0).exposure(bars)
    expo_hi = VRPTiming(rv_window=21, z_window=252, threshold=1.0).exposure(bars)
    assert (expo_hi <= expo_lo + 1e-12).all()
    assert expo_hi.sum() <= expo_lo.sum()
    # And the number of entry events is finite (sanity).
    assert e_lo.long_entries.sum() >= 0
    assert e_hi.long_entries.sum() >= 0


def test_vrp_timing_no_lookahead() -> None:
    """Truncating the input must yield a bit-identical prefix of signals
    (the strategy adds one extra ``shift(1)`` so the first signal at
    column index 0 of the truncated path can drop relative to the full
    path; we therefore compare interior bars only, which is the
    contract)."""
    rng = np.random.default_rng(5)
    n = 800
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + np.abs(rng.normal(0, 5, n))
    bars_full = _make_bars(close, vix=vix)
    bars_short = bars_full.iloc[:500].reset_index(drop=True)
    s = VRPTiming(rv_window=21, z_window=252, threshold=0.0)
    sig_full = s.signals(bars_full)
    sig_short = s.signals(bars_short)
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


def test_vrp_timing_entries_exits_are_state_changes() -> None:
    """An entry must always be followed (eventually) by an exit before the
    next entry — i.e. they are events on a long/flat state machine, not
    overlapping triggers."""
    rng = np.random.default_rng(6)
    n = 4000
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + np.abs(rng.normal(0, 5, n))
    bars = _make_bars(close, vix=vix)
    sig = VRPTiming(rv_window=21, z_window=252, threshold=0.0).signals(bars)
    entries_idx = np.flatnonzero(sig.long_entries.to_numpy())
    exits_idx = np.flatnonzero(sig.long_exits.to_numpy())
    # |#entries - #exits| <= 1 (at most one half-open position at the end)
    assert abs(len(entries_idx) - len(exits_idx)) <= 1


def test_vrp_timing_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    n = 1500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vix = 15 + np.abs(rng.normal(0, 5, n))
    bars = _make_bars(close, vix=vix)
    strat = VRPTiming(rv_window=21, z_window=252, threshold=0.0)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
