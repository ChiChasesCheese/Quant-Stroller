"""Unit tests for RollingHedgeRatio + PairsZReversion.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1]
  - against a hand-constructed spread path, entries / exits fire where
    the z-score logic predicts they must.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.pairs import RollingHedgeRatio
from quant.strategy.pairs_zreversion import PairsZReversion


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_with_xy(close: np.ndarray, x: np.ndarray, y: np.ndarray) -> pd.DataFrame:
    """Bars frame extended with the ``x`` / ``y`` columns RollingHedgeRatio expects."""
    df = _bars_from_close(close)
    df["x"] = x.astype(float)
    df["y"] = y.astype(float)
    return df


# ============================================================
#   RollingHedgeRatio
# ============================================================


def test_rhedge_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        RollingHedgeRatio(window=4)
    with pytest.raises(ValueError):
        RollingHedgeRatio(window=20, min_periods=1)


def test_rhedge_recovers_known_slope() -> None:
    """Generate y = 0.7*x + noise → rolling β ≈ 0.7 once the window fills."""
    rng = np.random.default_rng(11)
    n = 400
    x = np.cumsum(rng.normal(0, 0.01, n))  # log-price-like
    y = 0.7 * x + rng.normal(0, 0.0005, n)
    bars = _bars_with_xy(np.exp(y), x=x, y=y)
    beta = RollingHedgeRatio(window=120)(bars).dropna()
    # Tail half: regression target with low noise should sit around 0.7.
    tail = beta.iloc[-200:]
    assert tail.mean() == pytest.approx(0.7, abs=0.05)
    assert beta.name == "rhedge_120"


def test_rhedge_missing_columns_raises() -> None:
    bars = _bars_from_close(np.linspace(100, 110, 60))
    with pytest.raises(KeyError):
        RollingHedgeRatio(window=20)(bars)


def test_rhedge_no_lookahead() -> None:
    """β at bar t depends only on bars[:t+1]."""
    rng = np.random.default_rng(12)
    n = 300
    x = np.cumsum(rng.normal(0, 0.01, n))
    y = 0.5 * x + rng.normal(0, 0.001, n)
    bars_full = _bars_with_xy(np.exp(y), x=x, y=y)
    bars_short = bars_full.iloc[:200].reset_index(drop=True)
    beta_full = RollingHedgeRatio(window=60)(bars_full)
    beta_short = RollingHedgeRatio(window=60)(bars_short)
    pd.testing.assert_series_equal(
        beta_full.iloc[:200].reset_index(drop=True),
        beta_short.reset_index(drop=True),
        check_names=False,
    )


def test_rhedge_zero_variance_x_yields_nan() -> None:
    """Constant x → undefined slope → NaN, no division by zero crash."""
    n = 80
    x = np.ones(n)
    y = np.linspace(0, 1, n)
    bars = _bars_with_xy(np.exp(y), x=x, y=y)
    beta = RollingHedgeRatio(window=20)(bars)
    # At least the tail (window has filled) must be NaN.
    assert beta.iloc[-10:].isna().all()


# ============================================================
#   PairsZReversion
# ============================================================


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsZReversion(z_window=2)
    with pytest.raises(ValueError):
        PairsZReversion(entry_z=0)
    with pytest.raises(ValueError):
        PairsZReversion(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsZReversion(entry_z=1.0, exit_z=1.5)
    with pytest.raises(ValueError):
        PairsZReversion(entry_z=2.0, stop_z=1.5)
    with pytest.raises(ValueError):
        PairsZReversion(max_hold=-1)


def test_pairs_no_signal_on_constant_spread() -> None:
    """No volatility → undefined z → no entries."""
    bars = _bars_from_close(np.full(150, 1.0))
    sig = PairsZReversion(z_window=20).signals(bars)
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_pairs_short_input_does_not_crash() -> None:
    bars = _bars_from_close(np.linspace(0.9, 1.1, 8))
    sig = PairsZReversion(z_window=20).signals(bars)
    assert len(sig.long_entries) == 8
    assert sig.short_entries is not None
    assert len(sig.short_entries) == 8


def test_pairs_handles_leading_nan() -> None:
    rng = np.random.default_rng(21)
    n = 400
    spread = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    spread[:50] = np.nan
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=30).signals(bars)
    # No entries in the NaN region.
    assert not sig.long_entries.iloc[:50].any()
    assert sig.short_entries is not None and not sig.short_entries.iloc[:50].any()


def test_pairs_long_entry_on_downside_breach() -> None:
    """Construct a spread that drifts down ~3sigma from its rolling mean — must
    fire at least one long-spread entry (z << -entry_z) and an eventual exit."""
    rng = np.random.default_rng(22)
    n_warmup, n_drift = 200, 30
    warm = np.cumsum(rng.normal(0, 0.005, n_warmup))
    # Sharp, sustained drift down (3-4 sigma vs warmup vol).
    drift = warm[-1] + np.linspace(0, -0.20, n_drift)
    spread = np.exp(np.r_[warm, drift, np.full(40, drift[-1])])
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=20).signals(
        bars
    )
    assert sig.long_entries.sum() >= 1
    assert sig.long_exits.sum() >= 1


def test_pairs_short_entry_on_upside_breach() -> None:
    """Mirror of above — sustained upward drift fires a short-spread entry."""
    rng = np.random.default_rng(23)
    n_warmup, n_drift = 200, 30
    warm = np.cumsum(rng.normal(0, 0.005, n_warmup))
    drift = warm[-1] + np.linspace(0, 0.20, n_drift)
    spread = np.exp(np.r_[warm, drift, np.full(40, drift[-1])])
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=20).signals(
        bars
    )
    assert sig.short_entries is not None and sig.short_entries.sum() >= 1
    assert sig.short_exits is not None and sig.short_exits.sum() >= 1


def test_pairs_max_hold_force_exits() -> None:
    """Drifting spread that never reverts must be closed by max_hold."""
    rng = np.random.default_rng(24)
    n_warmup = 200
    warm = np.cumsum(rng.normal(0, 0.005, n_warmup))
    # After warmup, spread keeps trending down — pure drift, no reversion.
    drift = warm[-1] + np.linspace(0, -0.30, 100)
    spread = np.exp(np.r_[warm, drift])
    bars = _bars_from_close(spread)
    strat = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, stop_z=10.0, max_hold=5)
    sig = strat.signals(bars)
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        exits_idx = sig.long_exits[sig.long_exits].index.tolist()
        assert any(int(i) <= first_entry + strat.max_hold + 1 for i in exits_idx)


def test_pairs_stop_loss_force_exits() -> None:
    """A spread that blasts past stop_z must trigger a stop-loss exit."""
    rng = np.random.default_rng(25)
    n_warmup = 200
    warm = np.cumsum(rng.normal(0, 0.005, n_warmup))
    # Tame warmup, then a violent down-move that takes z well past 4sigma.
    drift = warm[-1] + np.linspace(0, -0.5, 80)
    spread = np.exp(np.r_[warm, drift])
    bars = _bars_from_close(spread)
    strat = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=999)
    sig = strat.signals(bars)
    # Trade(s) opened on the first downside breach; should be flushed before
    # max_hold runs out, since z keeps blowing through the floor.
    assert sig.long_entries.any()
    assert sig.long_exits.any()


def test_pairs_no_lookahead() -> None:
    """Causality: signals at any bar t are invariant to data after t."""
    rng = np.random.default_rng(26)
    n = 500
    spread = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars_full = _bars_from_close(spread)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    strat = PairsZReversion(z_window=60, max_hold=20)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    assert sig_full.short_entries is not None and sig_short.short_entries is not None
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:300].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_pairs_runs_under_vbt_engine() -> None:
    """Smoke test the long-only side through the VBT engine.

    VBT's long-only ``Portfolio.from_signals`` consumes ``long_entries`` and
    ``long_exits``; the short side is exercised separately in research code
    that builds full long/short PnL. This test only assures that the
    Strategy is *compatible* with the existing engine.
    """
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(27)
    n = 600
    spread = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars_from_close(spread)
    strat = PairsZReversion(z_window=60, entry_z=2.0, exit_z=0.5, max_hold=20)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])


def test_pairs_ar1_filter_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsZReversion(ar1_filter=1.5)
    with pytest.raises(ValueError):
        PairsZReversion(ar1_filter=-1.5)
    with pytest.raises(ValueError):
        PairsZReversion(ar1_window=5)


def test_pairs_ar1_filter_strictly_subset() -> None:
    """The AR(1) gate can only *remove* entries — never add them. So with
    ar1_filter set, total entry count must be <= the unfiltered baseline."""
    rng = np.random.default_rng(31)
    n = 800
    spread = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars_from_close(spread)
    base = PairsZReversion(z_window=60, entry_z=2.0).signals(bars)
    filt = PairsZReversion(z_window=60, entry_z=2.0, ar1_filter=-0.05).signals(bars)
    assert filt.long_entries.sum() <= base.long_entries.sum()
    assert filt.short_entries is not None and base.short_entries is not None
    assert filt.short_entries.sum() <= base.short_entries.sum()


def test_pairs_state_is_tri_state() -> None:
    """Across an entire run, no bar can be simultaneously long & short."""
    rng = np.random.default_rng(28)
    n = 500
    spread = np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars_from_close(spread)
    sig = PairsZReversion(z_window=40).signals(bars)
    # Reconstruct state from event series and verify mutual exclusivity.
    long_state = sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()
    assert sig.short_entries is not None and sig.short_exits is not None
    short_state = sig.short_entries.astype(int).cumsum() - sig.short_exits.astype(int).cumsum()
    assert ((long_state * short_state) == 0).all()
    assert long_state.between(0, 1).all()
    assert short_state.between(0, 1).all()
