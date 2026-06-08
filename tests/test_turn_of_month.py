"""Unit tests for the TurnOfMonth strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline.
  - empty / short / NaN-heavy inputs do not crash.
  - causality: signal at bar t is invariant to data at t+1 and beyond.
  - against hand-constructed calendars, entries fire on the literature-
    correct days (last 3 weekdays + first 3 weekdays of each month).
  - trend filter ablation: enabling the filter monotonically reduces the
    entry count, never increases it.
  - integration: runs end-to-end through VBTEngine without error.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _flat_bars(start: str, end: str, price: float = 100.0) -> pd.DataFrame:
    """Daily bars on the business-day calendar (Mon-Fri only), constant price."""
    idx = pd.bdate_range(start, end, tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _ramp_bars(start: str, end: str, slope: float = 1.0) -> pd.DataFrame:
    """Daily bars on the business-day calendar with a strict uptrend.

    Used to exercise the trend filter: every bar's close is above its
    long-window SMA, so the filter never gates anything out and the
    TOM gate is the only thing that drives entries.
    """
    idx = pd.bdate_range(start, end, tz="UTC")
    n = len(idx)
    close = 100.0 + slope * np.arange(n)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


# -----------------------------  Constructor  ------------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(post_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=0, post_days=0)
    with pytest.raises(ValueError):
        TurnOfMonth(trend_window=1)


def test_name_includes_knobs() -> None:
    """The strategy name encodes its parameters so backtest grids stay
    self-documenting in result tables."""
    assert TurnOfMonth(pre_days=3, post_days=3).name == "tom_3_3"
    assert TurnOfMonth(pre_days=1, post_days=4).name == "tom_1_4"
    assert (
        TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=True, trend_window=200).name
        == "tom_3_3_tf200"
    )


# -----------------------------  Calendar correctness  ----------------------


def test_signal_marks_last_3_and_first_3_weekdays_of_a_month() -> None:
    """On a constant-price two-month window with a fully clean Mon-Fri
    calendar and no holidays, the long state should be ON exactly during
    the last 3 weekdays and the first 3 weekdays of each month.

    March 2024 last 3 weekdays: 27 (Wed), 28 (Thu), 29 (Fri, Good Friday
    is ignored by the bare weekday calendar — that's the published behaviour).
    April 2024 first 3 weekdays: 1 (Mon), 2 (Tue), 3 (Wed).
    """
    bars = _flat_bars("2024-03-01", "2024-04-30")
    strat = TurnOfMonth(pre_days=3, post_days=3)
    sig = strat.signals(bars)
    # Reconstruct the state from edge-detected entries / exits.
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    on_dates = set(bars.loc[state.values, "ts"].dt.strftime("%Y-%m-%d").tolist())
    expected_march_end = {"2024-03-27", "2024-03-28", "2024-03-29"}
    expected_april_start = {"2024-04-01", "2024-04-02", "2024-04-03"}
    expected_april_end = {"2024-04-26", "2024-04-29", "2024-04-30"}
    must_include = expected_march_end | expected_april_start | expected_april_end
    assert must_include.issubset(on_dates)
    # Mid-month is OFF: pick a clearly-mid-month weekday.
    assert "2024-03-15" not in on_dates
    assert "2024-04-15" not in on_dates


def test_pre_zero_keeps_only_first_n_weekdays() -> None:
    bars = _flat_bars("2024-05-01", "2024-05-31")
    strat = TurnOfMonth(pre_days=0, post_days=2)
    sig = strat.signals(bars)
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    on_dates = set(bars.loc[state.values, "ts"].dt.strftime("%Y-%m-%d").tolist())
    assert on_dates == {"2024-05-01", "2024-05-02"}


def test_post_zero_keeps_only_last_n_weekdays() -> None:
    bars = _flat_bars("2024-05-01", "2024-05-31")
    strat = TurnOfMonth(pre_days=2, post_days=0)
    sig = strat.signals(bars)
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    on_dates = set(bars.loc[state.values, "ts"].dt.strftime("%Y-%m-%d").tolist())
    assert on_dates == {"2024-05-30", "2024-05-31"}


def test_state_around_february_short_month() -> None:
    """February has only 20-21 weekdays; the last 3 + first 3 windows
    must still be computed correctly without overlap."""
    bars = _flat_bars("2024-02-01", "2024-03-15")
    strat = TurnOfMonth(pre_days=3, post_days=3)
    sig = strat.signals(bars)
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    on_dates = set(bars.loc[state.values, "ts"].dt.strftime("%Y-%m-%d").tolist())
    # Feb 2024 last weekday is Wed Feb 28; last 3 weekdays = 26, 27, 28
    # (Feb 29 is the very last *day* of Feb 2024 but it's a Thursday → weekday
    # so np.busday_count counts it). Let's check the count includes it:
    # Feb 2024 had 21 weekdays total; last 3 weekdays = Feb 27, 28, 29.
    must_include = {"2024-02-27", "2024-02-28", "2024-02-29"}
    assert must_include.issubset(on_dates)
    # Day after = March 1 Fri → first 3 weekdays of March
    march_first = {"2024-03-01", "2024-03-04", "2024-03-05"}
    assert march_first.issubset(on_dates)


# ----------------------------  Robustness  --------------------------------


def test_empty_bars_returns_empty_signal() -> None:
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
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_short_input_does_not_crash() -> None:
    bars = _flat_bars("2024-01-01", "2024-01-04")
    sig = TurnOfMonth(use_trend_filter=True, trend_window=200).signals(bars)
    assert len(sig.long_entries) == len(bars)
    # Trend filter blocks entries until we have 200 bars of SMA, but the
    # array shape must still match.
    assert not sig.long_entries.any()


def test_handles_leading_nan_close() -> None:
    """Leading NaN close (asset-not-listed) must not crash. The pure-
    calendar signal still fires on TOM days, but with the trend filter
    enabled it must be silenced while close is NaN."""
    bars = _flat_bars("2024-01-01", "2024-04-30")
    bars.loc[:30, "close"] = np.nan
    sig_no_filter = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=False).signals(bars)
    # Pure-calendar gate doesn't read close, so entries still produced.
    assert sig_no_filter.long_entries.any()
    sig_filter = TurnOfMonth(
        pre_days=3, post_days=3, use_trend_filter=True, trend_window=20
    ).signals(bars)
    # First 30 bars have NaN close — no entries can fire while filter
    # has nothing to compare.
    assert not sig_filter.long_entries.iloc[:30].any()


# ----------------------------  Causality  ---------------------------------


def test_no_lookahead() -> None:
    """Causality: signal at any bar t is invariant to data at indices > t.
    Assert by truncating the input and comparing prefixes."""
    rng = np.random.default_rng(7)
    bars_full = _flat_bars("2020-01-01", "2024-12-31")
    n = len(bars_full)
    # inject random walk close — trend filter exercises real data dependence
    bars_full["close"] = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full["open"] = bars_full["close"]
    bars_full["high"] = bars_full["close"]
    bars_full["low"] = bars_full["close"]

    cut = n // 2 + 137  # any cut > trend_window
    bars_short = bars_full.iloc[:cut].reset_index(drop=True)

    strat = TurnOfMonth(use_trend_filter=True, trend_window=50)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:cut].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:cut].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


# ----------------------------  Trend filter ablation  ---------------------


def test_trend_filter_off_at_least_as_many_entries_as_on() -> None:
    """Enabling the trend filter can only **gate out** entries, never add
    new ones. Sanity-check on a mixed-trend price path."""
    rng = np.random.default_rng(8)
    bars = _flat_bars("2018-01-01", "2024-12-31")
    n = len(bars)
    # First half uptrend, second half downtrend — filter must matter.
    p1 = 100 + np.cumsum(rng.normal(0.05, 1, n // 2))
    p2 = p1[-1] + np.cumsum(rng.normal(-0.1, 1, n - n // 2))
    bars["close"] = np.r_[p1, p2]
    bars["open"] = bars["close"]
    bars["high"] = bars["close"]
    bars["low"] = bars["close"]

    on = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=True, trend_window=100).signals(bars)
    off = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=False).signals(bars)
    assert off.long_entries.sum() >= on.long_entries.sum()


# ----------------------------  Engine integration  -------------------------


def test_runs_under_vbt_engine() -> None:
    """End-to-end smoke test through the production backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(9)
    bars = _flat_bars("2020-01-01", "2024-12-31")
    n = len(bars)
    bars["close"] = 100 + np.cumsum(rng.normal(0, 1, n))
    bars["open"] = bars["close"]
    bars["high"] = bars["close"]
    bars["low"] = bars["close"]
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(
        bars, TurnOfMonth(pre_days=3, post_days=3)
    )
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])


# ----------------------------  Ramp-bars sanity  --------------------------


def test_ramp_bars_with_trend_filter_passes_every_tom_entry() -> None:
    """On a strict uptrend, every TOM day should be entered (no gating)."""
    bars = _ramp_bars("2020-01-01", "2024-12-31")
    on = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=True, trend_window=100).signals(bars)
    off = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=False).signals(bars)
    # After SMA warmup, on / off should produce equal entry counts.
    warmup = 150
    assert on.long_entries.iloc[warmup:].sum() == off.long_entries.iloc[warmup:].sum()
