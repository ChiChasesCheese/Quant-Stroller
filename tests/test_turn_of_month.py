"""Unit tests for TurnOfMonth.

Coverage:
  - dtype / shape / UTC discipline
  - empty input, short input, NaN-heavy input do not crash
  - argument validation
  - entries / exits land on the *calendar* days predicted by the rule
  - month-boundary truncation invariance (the strategy's only
    calendar-future dependency is on the *current* month's tail; tests
    therefore truncate at month boundaries to assert causality)
  - trend filter only ever *gates* entries — never adds them
  - end-to-end smoke through VBTEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.base import Signal
from quant.strategy.turn_of_month import TurnOfMonth

# ----- helpers ---------------------------------------------------------------


def _bdays(start: str, periods: int) -> pd.DatetimeIndex:
    """Business-day index (Mon-Fri only) in UTC. Mimics SPY's bar grid well
    enough for tests; we never feed market-holiday-aware data here."""
    return pd.bdate_range(start=start, periods=periods, tz="UTC")


def _bars_constant(price: float, periods: int, start: str = "2020-01-01") -> pd.DataFrame:
    idx = _bdays(start, periods)
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_random_walk(periods: int, start: str = "2020-01-01", seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = _bdays(start, periods)
    close = 100 + np.cumsum(rng.normal(0, 1, periods))
    s = pd.Series(close, index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ----- argument validation ---------------------------------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(post_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=0, post_days=0)
    with pytest.raises(ValueError):
        TurnOfMonth(trend_window=1)


def test_name_encodes_params() -> None:
    s1 = TurnOfMonth(pre_days=1, post_days=3)
    assert s1.name == "tom_pre1_post3"
    s2 = TurnOfMonth(pre_days=2, post_days=5, use_trend_filter=True, trend_window=200)
    assert s2.name == "tom_pre2_post5_trend200"


# ----- shape / boundary ------------------------------------------------------


def test_empty_input() -> None:
    empty = pd.DataFrame(
        {
            "ts": pd.Series([], dtype="datetime64[ns, UTC]"),
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
        }
    )
    sig = TurnOfMonth().signals(empty)
    assert isinstance(sig, Signal)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_short_input_does_not_crash() -> None:
    bars = _bars_constant(100.0, 3)
    sig = TurnOfMonth(pre_days=1, post_days=3).signals(bars)
    assert len(sig.long_entries) == 3
    # First 3 bars of January are in_post (post_days=3) so entry at bar 0.
    assert bool(sig.long_entries.iloc[0])


def test_handles_leading_nan_close() -> None:
    """The TOM rule is calendar-only (close is unused unless trend filter
    is on), so leading-NaN closes should still produce a valid signal."""
    bars = _bars_random_walk(120, seed=7)
    bars.loc[:30, "close"] = np.nan
    sig = TurnOfMonth(pre_days=1, post_days=3, use_trend_filter=False).signals(bars)
    assert len(sig.long_entries) == 120
    # No crash, signals are bool
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


# ----- core calendar correctness --------------------------------------------


def test_entries_land_on_expected_calendar_positions() -> None:
    """For a 6-month synthetic bar grid (Mon-Fri only, no holidays):

    With pre_days=1, post_days=3 the long window is:
      - last bar of each month (1 day)
      - first 3 bars of each month (3 days)

    These windows merge across the month boundary, so each month contains
    exactly two disjoint TOM windows: [first 3 bars] and [last 1 bar].
    We verify entries fire on the expected days.
    """
    bars = _bars_constant(100.0, periods=130, start="2020-01-01")
    sig = TurnOfMonth(pre_days=1, post_days=3).signals(bars)

    ts = bars["ts"]
    periods = ts.dt.tz_convert(None).dt.to_period("M")
    day_in_month = periods.groupby(periods).cumcount() + 1
    month_size = periods.groupby(periods).transform("count")
    days_to_end = month_size - day_in_month + 1

    expected_in_window = (day_in_month <= 3) | (days_to_end <= 1)
    expected_in_window = expected_in_window.astype(bool).reset_index(drop=True)
    prev = expected_in_window.shift(1, fill_value=False).astype(bool)
    expected_entries = expected_in_window & ~prev
    expected_exits = ~expected_in_window & prev

    pd.testing.assert_series_equal(
        sig.long_entries.reset_index(drop=True),
        expected_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig.long_exits.reset_index(drop=True),
        expected_exits.reset_index(drop=True),
        check_names=False,
    )


def test_entry_count_is_one_per_month_boundary() -> None:
    """With pre_days=1, post_days=3 there is exactly one *entry* per
    month-boundary (entering the merged last-1+first-3 window), except
    possibly at the data boundaries."""
    bars = _bars_constant(100.0, periods=260, start="2020-01-01")
    sig = TurnOfMonth(pre_days=1, post_days=3).signals(bars)
    n_months_with_entries = sig.long_entries.sum()
    # 260 business days covers roughly 12 months; expect ~12 entries
    # (one per month). Allow ±1 for boundary edge cases.
    assert 10 <= int(n_months_with_entries) <= 13


def test_pre_zero_means_post_only() -> None:
    """If pre_days=0, the only window is the first post_days of the month.
    Entries fire on the 1st trading day of each month; exits on the
    (post_days+1)-th day."""
    bars = _bars_constant(100.0, periods=120, start="2020-01-01")
    sig = TurnOfMonth(pre_days=0, post_days=3).signals(bars)

    ts = bars["ts"]
    periods = ts.dt.tz_convert(None).dt.to_period("M")
    day_in_month = periods.groupby(periods).cumcount() + 1

    # Entry on day 1 of each month, exit on day 4 of each month
    entries_idx = sig.long_entries.reset_index(drop=True)
    exits_idx = sig.long_exits.reset_index(drop=True)
    assert (day_in_month[entries_idx.values].unique() == [1]).all()
    assert (day_in_month[exits_idx.values].unique() == [4]).all()


# ----- causality / truncation invariance ------------------------------------


def test_no_lookahead_truncation_at_month_boundary() -> None:
    """Causality test: if we truncate the bars at a month boundary (so the
    truncated prefix contains only complete months), the signals on the
    prefix must be identical to the full-data signals on the same prefix.

    The strategy uses ``ts.groupby(periods).transform("count")`` to compute
    days-to-month-end, which inspects *future* bars within the same month.
    Truncating mid-month would therefore legitimately change the signals
    for that partial-month region. Truncating at a month boundary removes
    the ambiguity — those tail-bars belong to a (now-)complete prior month.
    """
    bars_full = _bars_random_walk(periods=400, start="2020-01-01", seed=42)
    # Find an index where the next bar is in a new month → that index is
    # the LAST bar of its month → truncating immediately AFTER is a clean
    # boundary.
    ts = bars_full["ts"]
    periods = ts.dt.tz_convert(None).dt.to_period("M")
    boundary_idx = int(np.where(periods.values[:-1] != periods.values[1:])[0][3])
    cut = boundary_idx + 1  # include the last-of-month bar in the prefix
    bars_short = bars_full.iloc[:cut].reset_index(drop=True)

    strat = TurnOfMonth(pre_days=1, post_days=3)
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


def test_no_lookahead_truncation_with_trend_filter() -> None:
    """Same invariance with the trend filter active. The filter is strictly
    causal (``rolling(...).shift(1)``) so this should also hold."""
    bars_full = _bars_random_walk(periods=600, start="2019-01-01", seed=99)
    ts = bars_full["ts"]
    periods = ts.dt.tz_convert(None).dt.to_period("M")
    boundary_idx = int(np.where(periods.values[:-1] != periods.values[1:])[0][6])
    cut = boundary_idx + 1
    bars_short = bars_full.iloc[:cut].reset_index(drop=True)

    strat = TurnOfMonth(pre_days=1, post_days=3, use_trend_filter=True, trend_window=100)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:cut].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )


# ----- trend filter is a *gate*, never an *adder* ---------------------------


def test_trend_filter_only_gates_never_adds() -> None:
    """The trend filter shrinks the *in-window* set (held-long days), never
    expands it. Entries can technically shift later in time when an earlier
    entry day was masked, so we assert the property on the held-long state
    rather than the entry boolean directly.
    """
    bars = _bars_random_walk(periods=800, start="2018-01-01", seed=11)
    on = TurnOfMonth(pre_days=1, post_days=3, use_trend_filter=True, trend_window=100).signals(bars)
    off = TurnOfMonth(pre_days=1, post_days=3, use_trend_filter=False).signals(bars)

    def held_long(sig: Signal) -> pd.Series:
        # Reconstruct the long/flat state by cumulating entries - exits.
        state = (sig.long_entries.astype(int) - sig.long_exits.astype(int)).cumsum()
        return state.astype(bool)

    held_on = held_long(on)
    held_off = held_long(off)
    # held_on must be a subset of held_off: no bar where filter says "long"
    # but no-filter says "flat".
    assert (held_on & ~held_off).sum() == 0
    # And typically the filter actually masks at least some bars.
    assert held_on.sum() < held_off.sum()


# ----- end-to-end ------------------------------------------------------------


def test_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    bars = _bars_random_walk(periods=500, start="2018-01-01", seed=5)
    strat = TurnOfMonth(pre_days=1, post_days=3)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == 500
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
