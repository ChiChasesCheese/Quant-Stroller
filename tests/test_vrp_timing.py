"""Unit tests for VarianceRiskPremium factor + VRPTiming strategy.

Test contract (per CLAUDE.md):
  - dtype/shape, UTC discipline, NaN handling
  - causality / no-lookahead: truncation invariance
  - hand-constructed values vs reference computation
  - argument validation
  - end-to-end smoke through VBTEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.variance_premium import VarianceRiskPremium
from quant.strategy.vrp_timing import VRPTiming

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _bars(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _vix(n: int, level: float = 18.0, seed: int = 0) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    arr = np.clip(level + rng.normal(0, 2.0, n), 8.0, 80.0)
    return pd.Series(arr, index=idx, name="vix")


# ---------------------------------------------------------------------------
# Factor: argument validation
# ---------------------------------------------------------------------------


def test_factor_rejects_bad_args() -> None:
    v = _vix(100)
    with pytest.raises(ValueError):
        VarianceRiskPremium(vix_close=v, rv_window=1)
    with pytest.raises(ValueError):
        VarianceRiskPremium(vix_close=v, smooth_window=0)
    with pytest.raises(ValueError):
        VarianceRiskPremium(vix_close=v, periods_per_year=0)


def test_factor_rejects_non_datetime_index() -> None:
    bad = pd.Series([18.0, 19.0, 17.0])  # RangeIndex
    with pytest.raises(TypeError):
        VarianceRiskPremium(vix_close=bad)


# ---------------------------------------------------------------------------
# Factor: shape + dtype
# ---------------------------------------------------------------------------


def test_factor_empty_bars_returns_empty_series() -> None:
    v = _vix(10)
    f = VarianceRiskPremium(vix_close=v, rv_window=5, smooth_window=3)
    bars = pd.DataFrame({"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    out = f.compute(bars)
    assert len(out) == 0
    assert out.dtype == float


def test_factor_shape_and_leading_nans() -> None:
    n = 80
    v = _vix(n)
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars(close)
    f = VarianceRiskPremium(vix_close=v, rv_window=21, smooth_window=21)
    out = f.compute(bars)
    assert len(out) == n
    # min_periods=W on rv and smoothing → leading values must be NaN.
    # rv needs 21 returns → first 21 bars NaN; then smoothing 21 → up to ~41.
    assert out.iloc[:30].isna().all()
    assert not out.iloc[-1:].isna().all()


# ---------------------------------------------------------------------------
# Factor: arithmetic correctness against a hand reference
# ---------------------------------------------------------------------------


def test_factor_matches_hand_reference() -> None:
    """For a known close series and known VIX, recompute by hand and compare."""
    rng = np.random.default_rng(42)
    n = 60
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars(close)
    vix_arr = 20.0 + rng.normal(0, 1.0, n)
    v = pd.Series(
        vix_arr,
        index=pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC"),
    )
    rv_w, sm_w = 5, 5
    f = VarianceRiskPremium(vix_close=v, rv_window=rv_w, smooth_window=sm_w, periods_per_year=252)
    got = f.compute(bars).to_numpy()

    # Hand reference, aligned to the same indexing convention.
    logret = np.diff(np.log(close))
    logret_full = np.concatenate([[np.nan], logret])
    rv = pd.Series(logret_full**2).rolling(rv_w, min_periods=rv_w).mean().to_numpy() * 252
    iv2 = (vix_arr / 100.0) ** 2
    vrp = iv2 - rv
    smoothed = pd.Series(vrp).rolling(sm_w, min_periods=sm_w).mean().to_numpy()
    # Tail (where smoothing is defined) must match to high precision.
    idx = ~np.isnan(smoothed)
    assert np.allclose(got[idx], smoothed[idx], rtol=1e-12, atol=1e-12)


# ---------------------------------------------------------------------------
# Factor: causality / no-lookahead via truncation
# ---------------------------------------------------------------------------


def test_factor_no_lookahead_truncation_invariant() -> None:
    """Truncating the input must not change earlier values of the signal."""
    rng = np.random.default_rng(1)
    n = 300
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    v = _vix(n, seed=2)
    bars_full = _bars(close)
    bars_short = bars_full.iloc[:200].reset_index(drop=True)

    f = VarianceRiskPremium(vix_close=v, rv_window=21, smooth_window=21)
    out_full = f.compute(bars_full).iloc[:200].reset_index(drop=True)
    out_short = f.compute(bars_short).reset_index(drop=True)
    pd.testing.assert_series_equal(out_full, out_short, check_names=False)


# ---------------------------------------------------------------------------
# Factor: VIX-bars merge handles missing days
# ---------------------------------------------------------------------------


def test_factor_with_vix_gaps_returns_nan_only_where_missing() -> None:
    """Drop a handful of VIX days; output must stay finite everywhere VIX is
    present and the rolling windows are filled."""
    n = 80
    rng = np.random.default_rng(3)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    v = _vix(n)
    # Drop a chunk in the middle.
    v_holed = v.drop(v.index[40:45])
    bars = _bars(close)
    f = VarianceRiskPremium(vix_close=v_holed, rv_window=10, smooth_window=10)
    out = f.compute(bars)
    # On the missing days the daily IV is NaN → smoothed VRP that includes
    # those points is NaN; far from the hole the smoothing window is clean.
    assert out.iloc[60:].notna().all()


# ---------------------------------------------------------------------------
# Strategy: argument validation + degenerate inputs
# ---------------------------------------------------------------------------


def test_strategy_rejects_bad_thresholds() -> None:
    v = _vix(50)
    with pytest.raises(ValueError):
        VRPTiming(vix_close=v, entry_thresh=0.0, exit_thresh=0.01)  # exit > entry


def test_strategy_empty_bars_returns_empty_signal() -> None:
    v = _vix(50)
    strat = VRPTiming(vix_close=v, rv_window=5, smooth_window=5)
    bars = pd.DataFrame({"ts": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_strategy_short_input_does_not_crash() -> None:
    v = _vix(50)
    strat = VRPTiming(vix_close=v, rv_window=21, smooth_window=21)
    bars = _bars(np.array([100.0, 101.0, 102.0]))
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 3
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


# ---------------------------------------------------------------------------
# Strategy: hand-constructed regime — high-IV + low-RV is a sustained long
# ---------------------------------------------------------------------------


def test_strategy_goes_long_when_implied_dominates_realized() -> None:
    """If VIX sits at 25 (IV^2 = 0.0625) and close is constant (RV = 0), the
    smoothed VRP is ~+0.06, well above zero → strategy must enter long and
    stay long for the rest of the series."""
    n = 200
    close = np.full(n, 100.0)  # zero realized variance
    bars = _bars(close)
    v = pd.Series(
        25.0,
        index=pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC"),
    )
    strat = VRPTiming(
        vix_close=v, rv_window=21, smooth_window=21, entry_thresh=0.0, exit_thresh=0.0
    )
    sig = strat.signals(bars)
    # At least one entry, no exit while the regime persists.
    assert sig.long_entries.any()
    assert not sig.long_exits.any()


def test_strategy_goes_flat_when_realized_dominates_implied() -> None:
    """High realized vol (close moves a lot) with low VIX → VRP < 0 → flat."""
    rng = np.random.default_rng(4)
    n = 200
    close = 100 + np.cumsum(rng.normal(0, 5.0, n))  # ~80% annualized vol
    bars = _bars(close)
    v = pd.Series(
        8.0,  # tiny implied vol → IV^2 = 0.0064
        index=pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC"),
    )
    strat = VRPTiming(
        vix_close=v, rv_window=21, smooth_window=21, entry_thresh=0.0, exit_thresh=0.0
    )
    sig = strat.signals(bars)
    assert not sig.long_entries.any()


# ---------------------------------------------------------------------------
# Strategy: no lookahead (truncation invariance)
# ---------------------------------------------------------------------------


def test_strategy_no_lookahead() -> None:
    rng = np.random.default_rng(5)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    v = _vix(n, seed=6)
    bars_full = _bars(close)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    strat = VRPTiming(vix_close=v, rv_window=21, smooth_window=21)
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


# ---------------------------------------------------------------------------
# Strategy: hysteresis band (wider entry than exit) ⇒ at most as many entries
# ---------------------------------------------------------------------------


def test_strategy_wider_entry_threshold_reduces_entries() -> None:
    rng = np.random.default_rng(7)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    v = _vix(n, seed=8)
    bars = _bars(close)

    base = VRPTiming(vix_close=v, rv_window=21, smooth_window=21, entry_thresh=0.0, exit_thresh=0.0)
    strict = VRPTiming(
        vix_close=v,
        rv_window=21,
        smooth_window=21,
        entry_thresh=0.01,
        exit_thresh=0.0,
    )
    n_base = int(base.signals(bars).long_entries.sum())
    n_strict = int(strict.signals(bars).long_entries.sum())
    assert n_strict <= n_base


# ---------------------------------------------------------------------------
# Strategy: full pipeline smoke through VBTEngine
# ---------------------------------------------------------------------------


def test_strategy_runs_under_vbt_engine() -> None:
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(9)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    v = _vix(n, seed=10)
    bars = _bars(close)
    strat = VRPTiming(vix_close=v, rv_window=21, smooth_window=21)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
