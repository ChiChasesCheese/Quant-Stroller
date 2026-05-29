"""Unit tests for TimeSeriesMomentum strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline (Signal series aligned with input bars)
  - empty / short / NaN-heavy inputs do not crash
  - causality: signal at bar t does not depend on close[t+k]
  - against a hand-constructed monotonic price path, sign of trailing
    return predicts long entry; against a monotonic *down* path with
    ``allow_short=True``, predicts short entry.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TimeSeriesMomentum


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


# ---------------------------------------------------------------- ctor


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TimeSeriesMomentum(lookback=1)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(skip=-1)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(rebalance=0)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(vol_threshold=-0.1)
    with pytest.raises(ValueError):
        TimeSeriesMomentum(vol_lookback=1)


def test_tsmom_name_encodes_config() -> None:
    a = TimeSeriesMomentum(lookback=126, skip=21, rebalance=5, allow_short=False)
    assert "L126" in a.name
    assert "s21" in a.name
    assert "r5" in a.name
    assert "lo" in a.name  # long-only
    b = TimeSeriesMomentum()  # defaults
    assert "ls" in b.name  # long-short default


# ---------------------------------------------------------------- shapes


def test_tsmom_empty_input_returns_empty_signal() -> None:
    """A zero-row frame must not crash and must give back zero-row series."""
    bars = _flat_bars(0)
    sig = TimeSeriesMomentum().signals(bars)
    assert len(sig.long_entries) == 0
    assert sig.long_entries.dtype == bool
    # allow_short defaults True so short series exist with same shape
    assert sig.short_entries is not None
    assert len(sig.short_entries) == 0


def test_tsmom_short_series_returns_no_signals() -> None:
    """Input shorter than the lookback: signal series should be all-False
    and the right length (no IndexError, no NaN propagation)."""
    strat = TimeSeriesMomentum(lookback=252, rebalance=21)
    sig = strat.signals(_flat_bars(50))
    assert len(sig.long_entries) == 50
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_tsmom_flat_price_emits_no_signals() -> None:
    """Trailing return is exactly zero everywhere → sign is zero → no events."""
    strat = TimeSeriesMomentum(lookback=20, rebalance=1)
    sig = strat.signals(_flat_bars(100))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()
    assert sig.short_exits is not None
    assert not sig.short_exits.any()


def test_tsmom_nan_close_does_not_crash() -> None:
    """Leading NaNs (asset-not-listed pattern) must not crash and must not
    produce a position during the NaN region."""
    rng = np.random.default_rng(7)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:50] = np.nan
    bars = _bars_from_close(close)
    sig = TimeSeriesMomentum(lookback=60, rebalance=5).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:50].any()


# ---------------------------------------------------------------- behavior


def test_tsmom_uptrend_fires_long_entry() -> None:
    """A monotonic uptrend over more than ``lookback`` bars must produce a
    long entry at the first rebalance bar where the trailing return is
    defined and positive."""
    n = 400
    # Steady 0.5%/day drift: trailing 60-day return is always ~+30%.
    close = 100.0 * (1.005 ** np.arange(n))
    bars = _bars_from_close(close)
    strat = TimeSeriesMomentum(lookback=60, rebalance=21, allow_short=True)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() >= 1
    # No shorts should ever fire on a pure uptrend.
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_tsmom_downtrend_fires_short_entry() -> None:
    """Monotonic downtrend → trailing return negative → short entry."""
    n = 400
    close = 100.0 * (0.995 ** np.arange(n))
    bars = _bars_from_close(close)
    strat = TimeSeriesMomentum(lookback=60, rebalance=21, allow_short=True)
    sig = strat.signals(bars)
    assert sig.short_entries is not None
    assert sig.short_entries.sum() >= 1
    # No longs on a pure downtrend.
    assert not sig.long_entries.any()


def test_tsmom_long_only_suppresses_shorts() -> None:
    """``allow_short=False`` must zero out short series entirely."""
    n = 400
    close = 100.0 * (0.995 ** np.arange(n))
    bars = _bars_from_close(close)
    strat = TimeSeriesMomentum(lookback=60, rebalance=21, allow_short=False)
    sig = strat.signals(bars)
    assert sig.short_entries is None
    assert sig.short_exits is None
    # And the long side fires no entries on a pure downtrend.
    assert not sig.long_entries.any()


def test_tsmom_rebalance_throttle_caps_event_count() -> None:
    """At rebalance=21 the signal can flip at most once every 21 bars, so the
    number of long+short entry events is bounded by ceil(n / 21).  At
    rebalance=1 the signal can flip every bar in noisy regimes."""
    rng = np.random.default_rng(11)
    n = 600
    # Path that visits both signs of the 60-day trailing return.
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)

    monthly = TimeSeriesMomentum(lookback=60, rebalance=21, allow_short=True).signals(bars)
    daily = TimeSeriesMomentum(lookback=60, rebalance=1, allow_short=True).signals(bars)

    mass_monthly = monthly.long_entries.sum() + (
        monthly.short_entries.sum() if monthly.short_entries is not None else 0
    )
    mass_daily = daily.long_entries.sum() + (
        daily.short_entries.sum() if daily.short_entries is not None else 0
    )
    # Monthly throttling can only *reduce* event count vs daily.
    assert mass_monthly <= mass_daily
    # And monthly cannot fire more than once per rebalance interval.
    assert mass_monthly <= int(np.ceil(n / 21))


def test_tsmom_dead_zone_suppresses_weak_signals() -> None:
    """With a large ``vol_threshold`` the dead-zone swallows almost every
    bar whose trailing return is within band; entry count must drop."""
    rng = np.random.default_rng(13)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    base = TimeSeriesMomentum(
        lookback=60, rebalance=1, allow_short=True, vol_threshold=0.0
    ).signals(bars)
    muted = TimeSeriesMomentum(
        lookback=60, rebalance=1, allow_short=True, vol_threshold=10.0, vol_lookback=60
    ).signals(bars)
    base_mass = base.long_entries.sum() + (
        base.short_entries.sum() if base.short_entries is not None else 0
    )
    muted_mass = muted.long_entries.sum() + (
        muted.short_entries.sum() if muted.short_entries is not None else 0
    )
    assert muted_mass <= base_mass


def test_tsmom_no_lookahead() -> None:
    """Causality: signals at any bar t must be invariant to data after t.
    Truncate the input and confirm the prefix of signals is bit-identical."""
    rng = np.random.default_rng(17)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:350].reset_index(drop=True)

    strat = TimeSeriesMomentum(lookback=60, rebalance=21, allow_short=True)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:350].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:350].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )
    assert sig_full.short_entries is not None
    assert sig_short.short_entries is not None
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:350].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_tsmom_skip_shifts_signal_window() -> None:
    """With ``skip = lookback`` the trailing return is computed entirely
    from the older half of the buffer; on an uptrend that started only
    after bar ``lookback``, ``skip=lookback`` must *not* fire a long entry
    until the older half also reflects the rally."""
    n = 400
    lookback = 60
    # Flat for the first 2*lookback bars, then sharp uptrend.
    close = np.empty(n, dtype=float)
    close[: 2 * lookback] = 100.0
    close[2 * lookback :] = 100.0 * (1.01 ** np.arange(n - 2 * lookback))
    bars = _bars_from_close(close)
    strat = TimeSeriesMomentum(lookback=lookback, skip=lookback, rebalance=1, allow_short=True)
    sig = strat.signals(bars)
    # Until bar 3*lookback, the trailing-skip window is still all flat -> no entry.
    assert not sig.long_entries.iloc[: 3 * lookback - 1].any()
    # By the end of the series the trailing-skip window has caught up.
    assert sig.long_entries.iloc[3 * lookback :].any()


def test_tsmom_runs_under_vbt_engine() -> None:
    """Smoke test through the long-only VBT pipeline.  VBTEngine ignores
    short signals (engine is long-only) so we only assert the equity
    curve has the right length and finite metrics."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(19)
    n = 500
    close = 100 + np.cumsum(rng.normal(0.05, 1, n))  # small drift
    bars = _bars_from_close(close)
    strat = TimeSeriesMomentum(lookback=60, rebalance=21, allow_short=False)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
