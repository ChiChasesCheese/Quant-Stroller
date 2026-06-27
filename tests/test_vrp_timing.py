"""Unit tests for VRP factor + VRPTiming strategy.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1] or VIX[t+1]
  - against a hand-constructed VIX + price path, the signal flips where
    the math says VRP crosses zero.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vrp import (
    VRPFactor,
    implied_var_from_vix,
    realized_var,
    variance_risk_premium,
)
from quant.strategy.vrp_timing import VRPTiming


def _bars_from_close(close: np.ndarray, start: str = "2020-01-01") -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _vix_series(values: np.ndarray, start: str = "2020-01-01") -> pd.Series:
    idx = pd.date_range(start, periods=len(values), freq="D", tz="UTC")
    return pd.Series(values.astype(float), index=idx)


# -----------------------------  Factor primitives  -----------------------------


def test_implied_var_from_vix_known_value() -> None:
    """VIX 20 → IV² = 0.04 annualized variance (i.e. 20 % vol)."""
    vix = pd.Series([20.0, 10.0, 40.0])
    iv = implied_var_from_vix(vix)
    np.testing.assert_allclose(iv.to_numpy(), [0.04, 0.01, 0.16])


def test_realized_var_constant_series_is_zero() -> None:
    """Zero returns -> zero variance (no NaN spew, no negative)."""
    close = pd.Series([100.0] * 50)
    rv = realized_var(close, window=10)
    # First 10 are NaN by rolling convention; rest are exact zero.
    assert rv.iloc[10:].eq(0.0).all()


def test_realized_var_rejects_window_lt_2() -> None:
    with pytest.raises(ValueError):
        realized_var(pd.Series([100.0, 101.0]), window=1)


def test_realized_var_matches_manual_calc() -> None:
    """Spot-check against a hand-computed log-return variance."""
    rng = np.random.default_rng(0)
    close = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 100))))
    rv = realized_var(close, window=20, periods_per_year=252)
    logret = np.log(close / close.shift(1))
    expected = float(logret.iloc[-20:].var(ddof=0) * 252)
    assert rv.iloc[-1] == pytest.approx(expected, rel=1e-12)


def test_variance_risk_premium_sign() -> None:
    """Synthetic: high implied vol + low realized vol → VRP > 0."""
    n = 60
    close = pd.Series(100.0 * np.exp(np.cumsum(np.full(n, 0.0))))  # zero RV
    vix = pd.Series(np.full(n, 25.0), index=close.index)  # IV² = 0.0625
    vrp = variance_risk_premium(vix, close, rv_window=20)
    # First 20 NaN (rolling), rest should be IV² since RV² == 0.
    assert vrp.iloc[-1] == pytest.approx(0.0625, abs=1e-12)


# -----------------------------  VRPFactor  -----------------------------


def test_vrp_factor_requires_vix_close_column() -> None:
    bars = _bars_from_close(np.full(50, 100.0))
    with pytest.raises(KeyError):
        VRPFactor()(bars)


def test_vrp_factor_runs_when_merged() -> None:
    n = 100
    close = 100.0 + np.cumsum(np.zeros(n))
    bars = _bars_from_close(close)
    bars["vix_close"] = 20.0  # constant 20 → IV² = 0.04
    out = VRPFactor(rv_window=21)(bars)
    assert len(out) == n
    assert out.name == "vrp_21"
    # After window fills, VRP = IV² - 0 = 0.04 (returns are zero on constant price).
    assert out.iloc[-1] == pytest.approx(0.04, abs=1e-12)


def test_vrp_factor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VRPFactor(rv_window=1)
    with pytest.raises(ValueError):
        VRPFactor(periods_per_year=0)


# -----------------------------  VRPTiming strategy  -----------------------------


def test_vrp_timing_rejects_bad_args() -> None:
    vix = _vix_series(np.full(10, 20.0))
    with pytest.raises(ValueError):
        VRPTiming(vix_close=vix, rv_window=1)
    with pytest.raises(ValueError):
        VRPTiming(vix_close=vix, lag=-1)
    with pytest.raises(ValueError):
        VRPTiming(vix_close=vix, periods_per_year=0)
    with pytest.raises(TypeError):
        VRPTiming(vix_close=[1, 2, 3])  # type: ignore[arg-type]


def test_vrp_timing_long_on_constant_high_vix() -> None:
    """Constant equity price (RV² = 0) + constant VIX 25 → VRP always > 0.

    After warm-up, the strategy must enter and stay long.
    """
    n = 200
    bars = _bars_from_close(np.full(n, 100.0))
    vix = _vix_series(np.full(n, 25.0))
    strat = VRPTiming(vix_close=vix, rv_window=21, threshold=0.0, lag=1)
    sig = strat.signals(bars)
    # Exactly one entry, no exit (we never become flat).
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0


def test_vrp_timing_flat_on_low_vix_high_rv() -> None:
    """High realized vol vs near-zero VIX → VRP < 0 → never long."""
    rng = np.random.default_rng(1)
    n = 200
    # Big random shocks → high realized vol (~30 % annualised).
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    bars = _bars_from_close(close)
    vix = _vix_series(np.full(n, 1.0))  # IV² = 0.0001 — tiny
    strat = VRPTiming(vix_close=vix, rv_window=21, threshold=0.0, lag=1)
    sig = strat.signals(bars)
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_vrp_timing_flips_at_threshold_crossing() -> None:
    """Construct VRP to cross zero exactly once and assert one entry, no exit
    until the crossing back."""
    n = 120
    # Constant price → RV² = 0 throughout.
    bars = _bars_from_close(np.full(n, 100.0))
    # First half VIX = 30 (IV²=0.09 > 0 → long); second half VIX = 0 (IV²=0 → flat).
    vix_vals = np.r_[np.full(60, 30.0), np.full(60, 0.0)]
    vix = _vix_series(vix_vals)
    strat = VRPTiming(vix_close=vix, rv_window=21, threshold=0.0, lag=1)
    sig = strat.signals(bars)
    # We expect exactly one long_entry (around the warm-up) and one long_exit
    # (after VIX collapses).
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 1
    # Exit must come strictly after the VIX regime change.
    exit_idx = int(sig.long_exits[sig.long_exits].index[0])
    assert exit_idx >= 60  # VIX drops at bar 60 (0-indexed)


def test_vrp_timing_no_lookahead_truncation_invariance() -> None:
    """Causality: signals computed on bars[:k] must be bit-identical to the
    first k elements of signals computed on the full series."""
    rng = np.random.default_rng(2)
    n = 400
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)

    vix_full = _vix_series(15.0 + 10.0 * rng.random(n))
    # Pass the SAME vix series to both strategies — the strategy is responsible
    # for ignoring VIX timestamps after the bars' last ts.
    strat = VRPTiming(vix_close=vix_full, rv_window=21, threshold=0.0, lag=1)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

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


def test_vrp_timing_short_input_does_not_crash() -> None:
    """Bars shorter than the rv_window → all-False signals, no crash."""
    bars = _bars_from_close(np.full(5, 100.0))
    vix = _vix_series(np.full(5, 20.0))
    strat = VRPTiming(vix_close=vix, rv_window=21, lag=1)
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_vrp_timing_handles_leading_nan_close() -> None:
    """Leading NaN closes (asset not yet listed) must not crash and must not
    fire signals while rolling stats are NaN."""
    rng = np.random.default_rng(3)
    n = 300
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    close[:40] = np.nan
    bars = _bars_from_close(close)
    vix = _vix_series(15.0 + 10.0 * rng.random(n))
    strat = VRPTiming(vix_close=vix, rv_window=21, lag=1)
    sig = strat.signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:40].any()


def test_vrp_timing_handles_missing_vix_via_ffill() -> None:
    """VIX prints sparser than equity bars (rare, but it happens around
    holidays) should ffill cleanly — no NaN holes in the signal."""
    n = 100
    bars = _bars_from_close(np.full(n, 100.0))
    # VIX only at every 5th equity timestamp.  Keep the tz-aware DatetimeIndex
    # intact — ``.values`` would silently strip the timezone and the strategy's
    # reindex would then miss every timestamp.
    sparse_idx = pd.DatetimeIndex(bars["ts"])[::5]
    vix = pd.Series(25.0, index=sparse_idx)
    strat = VRPTiming(vix_close=vix, rv_window=21, lag=1)
    sig = strat.signals(bars)
    # Should still produce a signal (constant high VIX + flat equity → long).
    assert sig.long_entries.any()


def test_vrp_timing_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(4)
    n = 500
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars_from_close(close)
    vix = _vix_series(15.0 + 10.0 * rng.random(n))
    strat = VRPTiming(vix_close=vix, rv_window=21, threshold=0.0, lag=1)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
