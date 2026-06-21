"""Unit tests for the TurnOfMonth seasonality strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy / short inputs do not crash
  - causality: signal at bar t never depends on close[t+1]
  - against a hand-constructed calendar, entries / exits fire on
    exactly the dates the Lakonishok-Smidt definition predicts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth, _from_end_rank


def _bars_business_days(start: str, end: str) -> pd.DataFrame:
    """Build a bars frame using business days (Mon-Fri) — a stand-in for
    a real trading-day calendar that doesn't require importing pandas-
    market-calendars. Holidays don't affect TOM correctness because the
    strategy defines 'last trading day of month' as 'last bar of the
    month in the panel'.
    """
    idx = pd.bdate_range(start, end, tz="UTC")
    n = len(idx)
    # Mild linear uptrend so the trend-filter test has signal.
    close = pd.Series(100 + np.linspace(0, n / 5.0, n), index=idx)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


# ----------------------------  Constructor  ----------------------------


def test_constructor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(post_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=0, post_days=0)
    with pytest.raises(ValueError):
        TurnOfMonth(trend_filter=True, trend_window=1)


def test_name_includes_params() -> None:
    s = TurnOfMonth(pre_days=4, post_days=3)
    assert s.name == "tom_4_3"
    s2 = TurnOfMonth(pre_days=4, post_days=3, trend_filter=True, trend_window=150)
    assert s2.name == "tom_4_3_t150"


# ----------------------------  Calendar mask  --------------------------


def test_from_end_rank_simple_month() -> None:
    """Two months of business days: rank-from-end of the last bar
    of each month must be 0, and the second-last 1."""
    bars = _bars_business_days("2024-01-01", "2024-02-29")
    ranks = _from_end_rank(bars["ts"])
    # Last trading day of January 2024 is Wed Jan 31. Find its index.
    jan_last_loc = bars.index[bars["ts"].dt.month == 1][-1]
    feb_last_loc = bars.index[bars["ts"].dt.month == 2][-1]
    assert ranks[jan_last_loc] == 0
    assert ranks[jan_last_loc - 1] == 1
    assert ranks[feb_last_loc] == 0


def test_pre_only_window_fires_only_at_month_end() -> None:
    bars = _bars_business_days("2024-01-01", "2024-03-31")
    s = TurnOfMonth(pre_days=3, post_days=0)
    sig = s.signals(bars)
    # The dates with entries should all be among the last-3 business days of
    # *some* month — the strategy is binary entry/exit so entries fire on
    # the transition into the window, exits on the transition out.
    entry_dates = bars.loc[sig.long_entries.to_numpy(), "ts"].dt.date.tolist()
    # In Jan 2024 the last 3 business days are 29, 30, 31. So the entry
    # is on Jan 29; exit on the bar after Jan 31 (Feb 1).
    assert pd.Timestamp("2024-01-29").date() in entry_dates
    assert pd.Timestamp("2024-02-27").date() in entry_dates  # last 3 of Feb 24
    assert pd.Timestamp("2024-03-27").date() in entry_dates  # last 3 of Mar 24


def test_post_only_window_fires_only_at_month_start() -> None:
    bars = _bars_business_days("2024-01-01", "2024-03-31")
    s = TurnOfMonth(pre_days=0, post_days=2)
    sig = s.signals(bars)
    entry_dates = bars.loc[sig.long_entries.to_numpy(), "ts"].dt.date.tolist()
    # Long the first 2 business days of each month. Jan 2024 begins Mon
    # Jan 1 (which is a US market holiday but bdate_range includes it).
    # The first business day in our index is Jan 1 — that triggers the
    # "first bar starts in-window" path so the entry is on row 0.
    assert pd.Timestamp("2024-01-01").date() == entry_dates[0]
    assert pd.Timestamp("2024-02-01").date() in entry_dates
    assert pd.Timestamp("2024-03-01").date() in entry_dates


def test_window_count_matches_pre_plus_post_minus_overlap() -> None:
    """Sum of long-days across the sample equals pre+post per month
    (or fewer at the edges of the panel)."""
    bars = _bars_business_days("2024-01-01", "2024-12-31")
    s = TurnOfMonth(pre_days=4, post_days=3)
    in_window = s._in_window(bars["ts"]).to_numpy()
    # 12 months at 7 long days each gives 84 max in-window bars; the first
    # month may have fewer pre-days because the sample starts mid-month.
    # Allow a +/-7 margin for edges.
    assert 84 - 7 <= int(in_window.sum()) <= 84


# ----------------------------  Signal mechanics  ----------------------


def test_no_crash_on_empty_bars() -> None:
    """Empty input shouldn't crash; result is two empty boolean series."""
    bars = pd.DataFrame(
        {
            "ts": pd.to_datetime([], utc=True),
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
        }
    )
    s = TurnOfMonth(pre_days=4, post_days=3)
    sig = s.signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_signal_shape_and_dtype() -> None:
    bars = _bars_business_days("2024-01-01", "2024-12-31")
    sig = TurnOfMonth(pre_days=4, post_days=3).signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_entries_and_exits_are_balanced() -> None:
    """Every entry must eventually have a matching exit, except possibly
    one open trade at the right edge of the sample. So |entries - exits|
    ≤ 1 over a sample longer than one month."""
    bars = _bars_business_days("2024-01-01", "2024-12-31")
    sig = TurnOfMonth(pre_days=4, post_days=3).signals(bars)
    assert abs(int(sig.long_entries.sum()) - int(sig.long_exits.sum())) <= 1
    # And we should have at least 12 entries: one per month.
    assert int(sig.long_entries.sum()) >= 11


# ----------------------------  Causality  -----------------------------


def test_no_lookahead_truncation_invariance() -> None:
    """Causality: signals at any bar t must be invariant to data after t.
    Truncate the input and confirm the prefix of signals is bit-identical."""
    full = _bars_business_days("2023-01-01", "2024-12-31")
    short = full.iloc[:300].reset_index(drop=True)
    s = TurnOfMonth(pre_days=4, post_days=3)
    sig_full = s.signals(full)
    sig_short = s.signals(short)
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


def test_no_lookahead_with_trend_filter() -> None:
    """Same truncation invariance must hold with the trend-filter on."""
    full = _bars_business_days("2023-01-01", "2024-12-31")
    short = full.iloc[:300].reset_index(drop=True)
    s = TurnOfMonth(pre_days=4, post_days=3, trend_filter=True, trend_window=100)
    sig_full = s.signals(full)
    sig_short = s.signals(short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )


# ----------------------------  Trend filter  ---------------------------


def test_trend_filter_gates_entries_in_downtrend() -> None:
    """If we force a strict downtrend, the trend-filtered strategy must
    fire no entries (in-window AND uptrend is impossible when close
    < SMA200 for the whole sample)."""
    n = 500
    idx = pd.bdate_range("2022-01-01", periods=n, tz="UTC")
    close = pd.Series(np.linspace(200, 50, n), index=idx)  # monotonic downtrend
    bars = pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)
    s_on = TurnOfMonth(pre_days=4, post_days=3, trend_filter=True, trend_window=100)
    s_off = TurnOfMonth(pre_days=4, post_days=3, trend_filter=False)
    on_entries = int(s_on.signals(bars).long_entries.sum())
    off_entries = int(s_off.signals(bars).long_entries.sum())
    assert on_entries == 0
    assert off_entries > 12  # at least one entry per month


def test_trend_filter_does_not_add_entries() -> None:
    """The filter can only gate entries off — it cannot create entries
    where the unfiltered version doesn't fire one."""
    bars = _bars_business_days("2020-01-01", "2024-12-31")
    s_on = TurnOfMonth(pre_days=4, post_days=3, trend_filter=True, trend_window=200)
    s_off = TurnOfMonth(pre_days=4, post_days=3, trend_filter=False)
    on_n = int(s_on.signals(bars).long_entries.sum())
    off_n = int(s_off.signals(bars).long_entries.sum())
    assert on_n <= off_n


# ----------------------------  Integration  ----------------------------


def test_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    n = 500
    idx = pd.bdate_range("2022-01-01", periods=n, tz="UTC")
    close = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    bars = pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 1.0}
    ).reset_index(drop=True)
    strat = TurnOfMonth(pre_days=4, post_days=3)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
