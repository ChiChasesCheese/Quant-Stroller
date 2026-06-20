"""Unit tests for TurnOfMonth.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signals at bar t never depend on data past the end of
    bar t's calendar month
  - against a hand-built calendar, entries/exits fire on the calendar
    days that the spec demands and nowhere else
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _business_days(start: str, end: str) -> pd.DatetimeIndex:
    """UTC-tz-aware business-day index between two YYYY-MM-DD strings."""
    return pd.bdate_range(start=start, end=end, tz="UTC")


def _bars_from_index(idx: pd.DatetimeIndex, close: float | np.ndarray = 100.0) -> pd.DataFrame:
    n = len(idx)
    if isinstance(close, (int, float)):
        c = np.full(n, float(close))
    else:
        c = np.asarray(close, dtype=float)
        assert len(c) == n
    return pd.DataFrame(
        {
            "ts": idx,
            "open": c,
            "high": c,
            "low": c,
            "close": c,
            "volume": np.ones(n),
        }
    ).reset_index(drop=True)


# ---------------------------- Construction --------------------------------


def test_tom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(days_before=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_after=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_before=0, days_after=0)
    with pytest.raises(ValueError):
        TurnOfMonth(use_trend_filter=True, trend_window=1)


def test_tom_name_encodes_params() -> None:
    s = TurnOfMonth(days_before=2, days_after=4)
    assert s.name == "tom_2_4"
    s2 = TurnOfMonth(days_before=1, days_after=3, use_trend_filter=True, trend_window=200)
    assert s2.name == "tom_1_3_t200"


# ---------------------------- Robustness ----------------------------------


def test_tom_empty_input_is_empty_output() -> None:
    strat = TurnOfMonth()
    bars = pd.DataFrame(
        {
            "ts": pd.DatetimeIndex([], tz="UTC"),
            "close": [],
            "open": [],
            "high": [],
            "low": [],
            "volume": [],
        }
    )
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_tom_missing_ts_column_raises() -> None:
    bars = pd.DataFrame({"close": [1.0, 2.0]})
    with pytest.raises(KeyError):
        TurnOfMonth().signals(bars)


def test_tom_short_input_does_not_crash() -> None:
    bars = _bars_from_index(_business_days("2024-01-01", "2024-01-05"))
    sig = TurnOfMonth(days_before=1, days_after=3).signals(bars)
    assert len(sig.long_entries) == 5
    # Days 0-2 are the first 3 bdays of Jan → in window. Day 3 is not in
    # window. So entry fires at day 0 and exit fires at day 3.
    assert sig.long_entries.iloc[0]
    assert int(sig.long_entries.sum()) == 1
    assert sig.long_exits.iloc[3]
    assert int(sig.long_exits.sum()) == 1


def test_tom_nan_close_does_not_break_signal_with_filter_off() -> None:
    """Without the trend filter, NaN closes must not influence the
    calendar-only signal."""
    idx = _business_days("2024-01-01", "2024-06-30")
    close = np.full(len(idx), 100.0)
    close[10:30] = np.nan  # gap in price data
    bars = _bars_from_index(idx, close)
    sig = TurnOfMonth(days_before=1, days_after=3).signals(bars)
    assert len(sig.long_entries) == len(idx)
    assert sig.long_entries.any()


# ---------------------------- Hand-checked calendar ------------------------


def test_tom_fires_on_first_three_and_last_one_business_day_of_month() -> None:
    """Hand-checked against a known calendar slice."""
    idx = _business_days("2024-01-01", "2024-03-31")
    bars = _bars_from_index(idx)
    sig = TurnOfMonth(days_before=1, days_after=3).signals(bars)

    # Days expected to be "in window" by calendar (pd.bdate_range uses
    # Mon-Fri only; ignores US holidays):
    #   Jan: 1 Mon, 2 Tue, 3 Wed (first 3) + 31 Wed (last 1)
    #   Feb: 1 Thu, 2 Fri, 5 Mon (first 3) + 29 Thu (last 1, leap year)
    #   Mar: 1 Fri, 4 Mon, 5 Tue (first 3) — Mar 29 is the data's last bar
    #       so the strategy intentionally does NOT flag it as EOM (we can
    #       only mark a bar as last-of-month when we observe the next month).
    expected_in_window = {
        "2024-01-01",
        "2024-01-02",
        "2024-01-03",
        "2024-01-31",
        "2024-02-01",
        "2024-02-02",
        "2024-02-05",
        "2024-02-29",
        "2024-03-01",
        "2024-03-04",
        "2024-03-05",
    }

    # An entry fires on the FIRST in-window day of each contiguous window.
    # Exit fires on the FIRST out-of-window day after a window.
    state = pd.Series(False, index=range(len(idx)))
    for i, d in enumerate(idx):
        state.iat[i] = d.strftime("%Y-%m-%d") in expected_in_window
    entries_expected = state & ~state.shift(1, fill_value=False)
    exits_expected = ~state & state.shift(1, fill_value=False)
    pd.testing.assert_series_equal(
        sig.long_entries.reset_index(drop=True).astype(bool),
        entries_expected.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig.long_exits.reset_index(drop=True).astype(bool),
        exits_expected.reset_index(drop=True),
        check_names=False,
    )


def test_tom_only_days_after_branch() -> None:
    """days_before=0 → only the first-of-month leg fires."""
    idx = _business_days("2024-01-01", "2024-02-29")
    bars = _bars_from_index(idx)
    sig = TurnOfMonth(days_before=0, days_after=2).signals(bars)
    # Total in-window count = 2 per month x 2 months = 4.
    assert int(sig.long_entries.sum()) == 2  # one entry per month
    # Last day of Jan / Feb must NOT be in the window with this config.
    is_last_jan = (idx.year == 2024) & (idx.month == 1)
    last_jan_pos = int(np.where(is_last_jan)[0][-1])
    assert not sig.long_entries.iloc[last_jan_pos]


def test_tom_only_days_before_branch() -> None:
    """days_after=0 → only the last-N-of-month leg fires."""
    idx = _business_days("2024-01-01", "2024-03-31")
    bars = _bars_from_index(idx)
    sig = TurnOfMonth(days_before=2, days_after=0).signals(bars)
    # First trading day of each month must NOT be in window.
    is_first_feb = (idx.year == 2024) & (idx.month == 2)
    first_feb_pos = int(np.where(is_first_feb)[0][0])
    assert not sig.long_entries.iloc[first_feb_pos]
    # Count entries equals (# of complete months we observe end of). We
    # see end of Jan and Feb (Mar end-of-month is the data's last bar; it
    # is not flagged as EOM by construction). So entries = 2.
    assert int(sig.long_entries.sum()) == 2


# ---------------------------- Causality / truncation -----------------------


def test_tom_no_lookahead_within_completed_months() -> None:
    """Truncating after a month boundary must not change any signal that
    lies inside a fully-observed month. We cut mid-July so that all of
    the January..June signals are settled in both runs."""
    idx = _business_days("2023-01-01", "2024-12-31")
    bars_full = _bars_from_index(idx)
    # Cut mid-July 2024 so June is fully observed in the short slice.
    july_mid = int(np.where((idx.year == 2024) & (idx.month == 7))[0][10])
    bars_short = bars_full.iloc[:july_mid].reset_index(drop=True)

    strat = TurnOfMonth(days_before=2, days_after=3)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    # Find the last index of June 2024 — the prefix up to and including
    # this index is fully determined by data inside completed months.
    end_of_june = int(np.where((idx.year == 2024) & (idx.month == 6))[0][-1]) + 1
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:end_of_june].reset_index(drop=True),
        sig_short.long_entries.iloc[:end_of_june].reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:end_of_june].reset_index(drop=True),
        sig_short.long_exits.iloc[:end_of_june].reset_index(drop=True),
        check_names=False,
    )


def test_tom_partial_last_month_does_not_inject_eom_signal() -> None:
    """If the data ends mid-month, the last bar must not be misflagged as
    the last business day of its month."""
    idx = _business_days("2024-01-01", "2024-02-15")  # Feb is incomplete
    bars = _bars_from_index(idx)
    sig = TurnOfMonth(days_before=2, days_after=0).signals(bars)
    # Last bar of data is Feb 15. It's NOT the EOM. No 'last 2 of Feb' signal
    # should ever fire (we never observe end of Feb).
    is_feb = (idx.year == 2024) & (idx.month == 2)
    feb_entries = sig.long_entries.to_numpy()[is_feb]
    assert not feb_entries.any()


# ---------------------------- Trend filter --------------------------------


def test_tom_trend_filter_gates_entries_only() -> None:
    """With the trend filter on, entries should be a subset of entries
    without the filter — never more."""
    idx = _business_days("2020-01-01", "2024-12-31")
    rng = np.random.default_rng(42)
    # Mix of trending-up and trending-down regimes to exercise the filter.
    close = 100 + np.cumsum(rng.normal(0.02, 1.0, len(idx)))
    bars = _bars_from_index(idx, close)

    off = TurnOfMonth(days_before=2, days_after=3, use_trend_filter=False)
    on = TurnOfMonth(days_before=2, days_after=3, use_trend_filter=True, trend_window=200)

    n_off = off.signals(bars).long_entries.sum()
    n_on = on.signals(bars).long_entries.sum()
    assert n_on <= n_off
    # Filter must do something on this seed (>0 difference) — otherwise the
    # test is vacuous.
    assert n_on < n_off


def test_tom_trend_filter_zero_entries_in_downtrend() -> None:
    """All-downtrend price path with the filter on yields zero entries."""
    idx = _business_days("2020-01-01", "2023-12-31")
    close = 100 - 0.05 * np.arange(len(idx))  # monotone decreasing
    bars = _bars_from_index(idx, close)
    sig = TurnOfMonth(days_before=2, days_after=3, use_trend_filter=True, trend_window=200).signals(
        bars
    )
    # After the trend SMA settles (~bar 200) every entry should be blocked.
    late = sig.long_entries.iloc[300:]
    assert not late.any()


# ---------------------------- Integration ---------------------------------


def test_tom_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    idx = _business_days("2020-01-01", "2024-12-31")
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(0.01, 1.0, len(idx)))
    bars = _bars_from_index(idx, close)
    strat = TurnOfMonth(days_before=1, days_after=3)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == len(idx)
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
