"""Unit tests for OvernightDrift + overnight/intraday return helpers.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline (Strategy ABC).
  - empty / very-short / NaN-heavy inputs do not crash.
  - causality: signal at bar t never depends on close[t+1] (truncation-
    invariance reflection).
  - against a hand-constructed price path, entries / exits fire where the
    trend-filter logic predicts they must.
  - return helpers match the algebraic identity total = (1+overnight)*(1+intraday)-1.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.overnight_drift import (
    OvernightDrift,
    intraday_returns,
    overnight_returns,
)


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_arrays(open_: np.ndarray, close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": open_.astype(float),
            "high": np.maximum(open_, close).astype(float),
            "low": np.minimum(open_, close).astype(float),
            "close": close.astype(float),
            "volume": np.ones(n),
        }
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    """Helper for trend-filter tests where open == close is fine."""
    return _bars_from_arrays(close, close)


# -------------------------  Strategy: arg validation  -------------------------


def test_overnight_drift_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        OvernightDrift(trend_window=1)
    with pytest.raises(ValueError):
        OvernightDrift(trend_window=0)


# -------------------------  Strategy: degenerate inputs  ----------------------


def test_overnight_drift_no_signal_on_constant_price() -> None:
    """Constant price → 200-DMA equals price and ``close > sma`` is strict-false."""
    strat = OvernightDrift(trend_window=20)
    sig = strat.signals(_flat_bars(80))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_overnight_drift_short_input_does_not_crash() -> None:
    """Series shorter than the trend window: no SMA, no signals."""
    strat = OvernightDrift(trend_window=200)
    sig = strat.signals(_flat_bars(5))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_overnight_drift_handles_leading_nan_close() -> None:
    """Leading-NaN closes (asset not yet listed) must not crash and must
    produce no entries inside the NaN region."""
    rng = np.random.default_rng(11)
    n = 400
    close = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    close[:60] = np.nan
    bars = _bars_from_close(close)
    sig = OvernightDrift(trend_window=100).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:60].any()
    assert not sig.long_exits.iloc[:60].any()


# -------------------------  Strategy: positive case  --------------------------


def test_overnight_drift_entries_during_uptrend() -> None:
    """Sustained uptrend → at least one regime-on entry, regime stays on
    while price keeps trending above the SMA."""
    n = 400
    close = np.linspace(100, 200, n)
    bars = _bars_from_close(close)
    sig = OvernightDrift(trend_window=100).signals(bars)
    assert sig.long_entries.sum() >= 1
    # An uptrend after the SMA warm-up should have many more entry-bars
    # than exit-bars (regime turns on once and stays on).
    assert sig.long_entries.sum() >= sig.long_exits.sum()


def test_overnight_drift_exits_when_price_falls_below_sma() -> None:
    """Construct an explicit up-then-down path; expect at least one regime
    exit after the down phase pushes price below the 200-DMA."""
    up = np.linspace(100, 200, 250)
    down = np.linspace(200, 80, 200)
    close = np.concatenate([up, down])
    bars = _bars_from_close(close)
    sig = OvernightDrift(trend_window=100).signals(bars)
    assert sig.long_exits.sum() >= 1
    # The first exit must occur after the trend turn-down has had time to
    # drag the SMA below the price line — i.e. somewhere in the down phase.
    exit_positions = np.where(sig.long_exits.to_numpy())[0]
    assert exit_positions.min() >= len(up)


def test_overnight_drift_filter_off_holds_every_bar() -> None:
    """With the trend filter disabled, regime is 'on' from bar 0: exactly
    one long-entry event and no exits."""
    n = 200
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    sig = OvernightDrift(trend_window=20, use_trend_filter=False).signals(bars)
    assert sig.long_entries.sum() == 1
    assert sig.long_entries.iloc[0]
    assert sig.long_exits.sum() == 0


# -------------------------  Strategy: causality audit  -----------------------


def test_overnight_drift_no_lookahead() -> None:
    """Signals at any bar ``t`` must be invariant to data appended after ``t``.

    Assert by truncating the input and confirming the prefix of signals is
    bit-identical — the canonical truncation-invariance reflection.
    """
    rng = np.random.default_rng(13)
    n = 500
    close = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)

    strat = OvernightDrift(trend_window=100)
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


# -------------------------  Return-helper algebra  ----------------------------


def test_overnight_returns_first_bar_is_nan() -> None:
    """No prior close → ``overnight_return[0]`` is NaN."""
    bars = _bars_from_arrays(np.array([100.0, 102.0, 99.0]), np.array([101.0, 103.0, 100.0]))
    r = overnight_returns(bars)
    assert np.isnan(r.iloc[0])
    # Bar 1: open=102, prev_close=101 -> 102/101 - 1
    assert r.iloc[1] == pytest.approx(102.0 / 101.0 - 1.0)
    # Bar 2: open=99, prev_close=103 -> 99/103 - 1
    assert r.iloc[2] == pytest.approx(99.0 / 103.0 - 1.0)


def test_intraday_returns_match_open_close() -> None:
    """``intraday[t]`` is exactly ``close[t]/open[t] - 1`` — no shifting."""
    bars = _bars_from_arrays(np.array([100.0, 102.0, 99.0]), np.array([101.0, 103.0, 100.0]))
    r = intraday_returns(bars)
    assert r.iloc[0] == pytest.approx(101.0 / 100.0 - 1.0)
    assert r.iloc[1] == pytest.approx(103.0 / 102.0 - 1.0)
    assert r.iloc[2] == pytest.approx(100.0 / 99.0 - 1.0)


def test_overnight_plus_intraday_equals_close_to_close() -> None:
    """Algebraic identity: ``(1 + overnight[t]) * (1 + intraday[t]) - 1 ==
    close[t] / close[t-1] - 1``.  This guarantees the decomposition is
    arithmetically self-consistent and uses no future data on either leg.
    """
    rng = np.random.default_rng(17)
    n = 200
    op = 100 + np.cumsum(rng.normal(0.02, 1.0, n))
    cl = op + rng.normal(0.05, 0.5, n)
    bars = _bars_from_arrays(op, cl)
    ov = overnight_returns(bars)
    intra = intraday_returns(bars)
    c2c = pd.Series(cl).pct_change(fill_method=None).reset_index(drop=True).astype(float)
    composed = (1.0 + ov) * (1.0 + intra) - 1.0
    # Drop the leading NaN row for comparison.
    pd.testing.assert_series_equal(
        composed.iloc[1:].reset_index(drop=True),
        c2c.iloc[1:].reset_index(drop=True),
        check_names=False,
        rtol=1e-12,
    )


def test_overnight_returns_no_lookahead() -> None:
    """``overnight_returns(bars[:n])`` is a prefix of ``overnight_returns(bars[:n+m])``."""
    rng = np.random.default_rng(19)
    n = 300
    op = 100 + np.cumsum(rng.normal(0.0, 1.0, n))
    cl = op + rng.normal(0.0, 0.3, n)
    bars_full = _bars_from_arrays(op, cl)
    bars_short = bars_full.iloc[:200].reset_index(drop=True)

    full = overnight_returns(bars_full)
    short = overnight_returns(bars_short)
    pd.testing.assert_series_equal(
        full.iloc[:200].reset_index(drop=True),
        short.reset_index(drop=True),
        check_names=False,
    )
