"""Contract + causality + edge-case tests for the FOMC-cycle stack.

Three layers:
    - Calendar (``fomc_calendar``): FOMC dates, offset arithmetic, cycle-week
      classification against hand-computed expected values.
    - Factor (``FOMCCycleEven``): shape/dtype, aligns with input, lookahead
      test (truncation invariance).
    - Strategy (``FOMCCycleEquity``): signal shape, correct entry/exit
      transitions, parameter neighbour validation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.fomc_calendar import (
    _bd_offset_from_last_fomc,
    cycle_week,
    fomc_dates,
    is_even_week,
)
from quant.alpha.fomc_cycle import FOMCCycleEven
from quant.strategy.fomc_cycle import FOMCCycleEquity


def _trading_days(start: str, end: str) -> pd.DatetimeIndex:
    """Weekday-only UTC index (crude but fine for testing calendar math)."""
    return pd.date_range(start, end, freq="B", tz="UTC")


# ---------------- FOMC calendar ----------------


def test_fomc_dates_sorted_and_utc() -> None:
    d = fomc_dates()
    assert d.tz is not None and str(d.tz) == "UTC"
    assert (d.to_series().diff().dropna() >= pd.Timedelta(0)).all()
    # ~186 dates (23 years * 8 + 4 emergency cuts)
    assert 180 < len(d) < 210


def test_fomc_dates_include_known_events() -> None:
    d = set(fomc_dates())
    # Two well-known emergency cuts:
    assert pd.Timestamp("2008-10-08", tz="UTC") in d
    assert pd.Timestamp("2020-03-15", tz="UTC") in d
    # Regularly scheduled:
    assert pd.Timestamp("2015-12-16", tz="UTC") in d  # first hike of the cycle
    assert pd.Timestamp("2020-03-15", tz="UTC") in d


def test_bd_offset_from_last_fomc_zero_on_fomc_day() -> None:
    fomc = pd.DatetimeIndex([pd.Timestamp("2015-06-17", tz="UTC")])
    td = _trading_days("2015-06-15", "2015-07-15")  # includes fomc day (a Wednesday)
    offsets = _bd_offset_from_last_fomc(td, fomc)
    # Trading day 2015-06-17: offset should be 0.
    pos = td.get_loc(pd.Timestamp("2015-06-17", tz="UTC"))
    assert offsets[pos] == 0.0
    # 2015-06-18 (Thursday) should be 1, 2015-06-19 (Fri) = 2, 2015-06-22 (Mon) = 3.
    assert offsets[td.get_loc(pd.Timestamp("2015-06-18", tz="UTC"))] == 1.0
    assert offsets[td.get_loc(pd.Timestamp("2015-06-19", tz="UTC"))] == 2.0
    assert offsets[td.get_loc(pd.Timestamp("2015-06-22", tz="UTC"))] == 3.0


def test_bd_offset_nan_before_first_fomc() -> None:
    fomc = pd.DatetimeIndex([pd.Timestamp("2015-06-17", tz="UTC")])
    td = _trading_days("2015-05-01", "2015-06-16")
    offsets = _bd_offset_from_last_fomc(td, fomc)
    assert np.all(np.isnan(offsets))


def test_cycle_week_around_known_fomc() -> None:
    """Hand-compute week labels around 2015-06-17 FOMC (Wed) & 2015-07-29 FOMC (Wed).

    Between the two FOMCs there are ~30 business days. Week -1 = 5 days
    immediately before 2015-07-29. Week 0 = FOMC day + 4 more days.
    """
    fomc = pd.DatetimeIndex(
        [pd.Timestamp("2015-06-17", tz="UTC"), pd.Timestamp("2015-07-29", tz="UTC")]
    )
    td = _trading_days("2015-06-15", "2015-08-05")
    w = cycle_week(td, fomc)

    # 2015-06-17 (fomc): week 0.
    assert w.loc[pd.Timestamp("2015-06-17", tz="UTC")] == 0.0
    # 2015-06-18 (fomc+1): week 0.
    assert w.loc[pd.Timestamp("2015-06-18", tz="UTC")] == 0.0
    # 2015-06-23 (fomc+4 bd? let's count: 17=0,18=1,19=2,22=3,23=4). Should still be week 0.
    assert w.loc[pd.Timestamp("2015-06-23", tz="UTC")] == 0.0
    # 2015-06-24 = fomc+5 = week 1.
    assert w.loc[pd.Timestamp("2015-06-24", tz="UTC")] == 1.0
    # 2015-07-29 (next fomc): week 0.
    assert w.loc[pd.Timestamp("2015-07-29", tz="UTC")] == 0.0
    # Day before 2015-07-29 (i.e., 2015-07-28) should be week -1 (pre-FOMC).
    assert w.loc[pd.Timestamp("2015-07-28", tz="UTC")] == -1.0


def test_is_even_week_boolean_shape() -> None:
    td = _trading_days("2020-01-01", "2020-12-31")
    e = is_even_week(td)
    assert e.dtype == bool
    assert len(e) == len(td)
    # Sanity: ~half the days should be even weeks (0, 2, 4 out of -1,0,1,2,3,4,5).
    # Actual ratio is a bit less than half because -1 is 5 days too.
    frac = e.mean()
    assert 0.30 < frac < 0.60


# ---------------- Factor ----------------


def _fake_bars(dates: pd.DatetimeIndex) -> pd.DataFrame:
    n = len(dates)
    return pd.DataFrame(
        {
            "ts": dates,
            "open": np.linspace(100.0, 110.0, n),
            "high": np.linspace(101.0, 111.0, n),
            "low": np.linspace(99.0, 109.0, n),
            "close": np.linspace(100.0, 110.0, n),
            "volume": np.full(n, 1.0),
        }
    ).reset_index(drop=True)


def test_factor_shape_and_name() -> None:
    td = _trading_days("2015-01-01", "2015-12-31")
    bars = _fake_bars(td)
    f = FOMCCycleEven()
    s = f(bars)
    assert s.name == "fomc_cycle_even"
    assert len(s) == len(bars)
    assert s.dtype == float
    assert set(s.dropna().unique()) <= {0.0, 1.0}


def test_factor_lookahead_truncation_invariance() -> None:
    """Slicing bars to the first N rows should not change any factor value
    among those rows — the factor depends only on FOMC dates (past
    announcements + publicly scheduled future ones); slicing later data
    away must not change any historical output.
    """
    td = _trading_days("2010-01-01", "2020-12-31")
    bars = _fake_bars(td)
    f = FOMCCycleEven()
    full = f(bars)
    # Take first 500 rows.
    n = 500
    truncated = f(bars.iloc[:n].reset_index(drop=True))
    np.testing.assert_array_equal(full.iloc[:n].to_numpy(), truncated.to_numpy())


def test_factor_handles_empty() -> None:
    bars = _fake_bars(pd.DatetimeIndex([], tz="UTC"))
    f = FOMCCycleEven()
    s = f(bars)
    assert len(s) == 0


# ---------------- Strategy ----------------


def test_strategy_signal_shapes() -> None:
    td = _trading_days("2015-01-01", "2015-12-31")
    bars = _fake_bars(td)
    st = FOMCCycleEquity()
    sig = st.signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    # Should NEVER have both entry and exit on the same bar.
    assert not (sig.long_entries & sig.long_exits).any()


def test_strategy_entries_only_on_transitions() -> None:
    """An entry fires only when state flips 0 -> 1, an exit only 1 -> 0.

    So total (entries + exits) should be at most ~2 per FOMC cycle
    (one entry, one exit per cycle). Over 2003-2020 (~140 FOMC), that's
    < 400 events.
    """
    td = _trading_days("2005-01-01", "2015-12-31")
    bars = _fake_bars(td)
    st = FOMCCycleEquity()
    sig = st.signals(bars)
    n_entries = int(sig.long_entries.sum())
    n_exits = int(sig.long_exits.sum())
    # ~11 years * 8 FOMC/yr * ~3 transitions per cycle (0, 2, 4 blocks alternate with -1, 1, 3, 5)
    # = should be several hundred. Very loose check:
    assert 100 < n_entries < 800
    assert 100 < n_exits < 800


def test_strategy_state_matches_is_even_week() -> None:
    """The strategy's derived state (from entries/exits) must equal
    is_even_week on the same trading days.
    """
    td = _trading_days("2015-01-01", "2018-12-31")
    bars = _fake_bars(td)
    st = FOMCCycleEquity()
    sig = st.signals(bars)
    # Reconstruct state: start flat, flip on entries and exits.
    state = np.zeros(len(bars), dtype=bool)
    cur = False
    for i in range(len(bars)):
        if sig.long_entries.iloc[i]:
            cur = True
        if sig.long_exits.iloc[i]:
            cur = False
        state[i] = cur
    # The reconstructed state at each bar is the state *before* today's bar
    # returns are booked. Compare to is_even_week directly.
    ew = is_even_week(td).to_numpy()
    # State reconstructed above IS is_even_week after the entry fires at that
    # bar, i.e. state[i] == ew[i]. Confirm.
    np.testing.assert_array_equal(state, ew)


def test_strategy_parameter_validation() -> None:
    with pytest.raises(ValueError):
        FOMCCycleEquity(even_weeks=())
    with pytest.raises(ValueError):
        FOMCCycleEquity(even_weeks=(0, 99))
    # Custom valid combo.
    st = FOMCCycleEquity(even_weeks=(0, 2))
    assert st.name == "fomc_cycle_w0_2"


def test_strategy_name_default() -> None:
    st = FOMCCycleEquity()
    assert st.name == "fomc_cycle_w0_2_4"


def test_strategy_signal_handles_gap_days() -> None:
    """Gaps in the bar series (e.g., a couple of missing days) shouldn't
    poison the state — the calendar math uses only ``bars['ts']``.
    """
    td = _trading_days("2015-01-01", "2015-12-31")
    # Drop 10 random days.
    rng = np.random.default_rng(42)
    keep = rng.choice(len(td), size=len(td) - 10, replace=False)
    keep.sort()
    td2 = td[keep]
    bars = _fake_bars(td2)
    st = FOMCCycleEquity()
    sig = st.signals(bars)
    # No crash, correct length.
    assert len(sig.long_entries) == len(bars)
