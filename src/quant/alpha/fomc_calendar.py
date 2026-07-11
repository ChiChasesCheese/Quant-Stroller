"""FOMC meeting calendar (2003-2026) + cycle-week signal.

Public information: scheduled Federal Open Market Committee meeting dates,
from the Federal Reserve's published calendar (federalreserve.gov). The
announcement timestamp is the *last day* of each 2-day meeting; that is when
the FOMC statement is released (2:00 p.m. ET) and the effect studied here.

Includes unscheduled inter-meeting cuts (e.g., 2008-01-22, 2008-10-08,
2020-03-03, 2020-03-15) because the Cieslak-Morse-Vissing-Jorgensen (2019)
FOMC-cycle literature treats all announcement events as cycle-resetting.

Dates are stored as UTC-midnight timestamps for compatibility with the daily
CsvBarStore convention.

References
----------
Cieslak, Morse, Vissing-Jorgensen (2019) "Stock Returns over the FOMC Cycle",
Journal of Finance 74(5): 2201-2248.
Lucca, Moench (2015) "The Pre-FOMC Announcement Drift", Journal of Finance 70(1).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

_FOMC_DATES_STR: tuple[str, ...] = (
    # 2003
    "2003-01-29",
    "2003-03-18",
    "2003-05-06",
    "2003-06-25",
    "2003-08-12",
    "2003-09-16",
    "2003-10-28",
    "2003-12-09",
    # 2004
    "2004-01-28",
    "2004-03-16",
    "2004-05-04",
    "2004-06-30",
    "2004-08-10",
    "2004-09-21",
    "2004-11-10",
    "2004-12-14",
    # 2005
    "2005-02-02",
    "2005-03-22",
    "2005-05-03",
    "2005-06-30",
    "2005-08-09",
    "2005-09-20",
    "2005-11-01",
    "2005-12-13",
    # 2006
    "2006-01-31",
    "2006-03-28",
    "2006-05-10",
    "2006-06-29",
    "2006-08-08",
    "2006-09-20",
    "2006-10-25",
    "2006-12-12",
    # 2007
    "2007-01-31",
    "2007-03-21",
    "2007-05-09",
    "2007-06-28",
    "2007-08-07",
    "2007-08-17",  # inter-meeting discount-rate cut
    "2007-09-18",
    "2007-10-31",
    "2007-12-11",
    # 2008
    "2008-01-22",  # inter-meeting cut
    "2008-01-30",
    "2008-03-18",
    "2008-04-30",
    "2008-06-25",
    "2008-08-05",
    "2008-09-16",
    "2008-10-08",  # coordinated emergency cut
    "2008-10-29",
    "2008-12-16",
    # 2009
    "2009-01-28",
    "2009-03-18",
    "2009-04-29",
    "2009-06-24",
    "2009-08-12",
    "2009-09-23",
    "2009-11-04",
    "2009-12-16",
    # 2010
    "2010-01-27",
    "2010-03-16",
    "2010-04-28",
    "2010-06-23",
    "2010-08-10",
    "2010-09-21",
    "2010-11-03",
    "2010-12-14",
    # 2011
    "2011-01-26",
    "2011-03-15",
    "2011-04-27",
    "2011-06-22",
    "2011-08-09",
    "2011-09-21",
    "2011-11-02",
    "2011-12-13",
    # 2012
    "2012-01-25",
    "2012-03-13",
    "2012-04-25",
    "2012-06-20",
    "2012-08-01",
    "2012-09-13",
    "2012-10-24",
    "2012-12-12",
    # 2013
    "2013-01-30",
    "2013-03-20",
    "2013-05-01",
    "2013-06-19",
    "2013-07-31",
    "2013-09-18",
    "2013-10-30",
    "2013-12-18",
    # 2014
    "2014-01-29",
    "2014-03-19",
    "2014-04-30",
    "2014-06-18",
    "2014-07-30",
    "2014-09-17",
    "2014-10-29",
    "2014-12-17",
    # 2015
    "2015-01-28",
    "2015-03-18",
    "2015-04-29",
    "2015-06-17",
    "2015-07-29",
    "2015-09-17",
    "2015-10-28",
    "2015-12-16",
    # 2016
    "2016-01-27",
    "2016-03-16",
    "2016-04-27",
    "2016-06-15",
    "2016-07-27",
    "2016-09-21",
    "2016-11-02",
    "2016-12-14",
    # 2017
    "2017-02-01",
    "2017-03-15",
    "2017-05-03",
    "2017-06-14",
    "2017-07-26",
    "2017-09-20",
    "2017-11-01",
    "2017-12-13",
    # 2018
    "2018-01-31",
    "2018-03-21",
    "2018-05-02",
    "2018-06-13",
    "2018-08-01",
    "2018-09-26",
    "2018-11-08",
    "2018-12-19",
    # 2019
    "2019-01-30",
    "2019-03-20",
    "2019-05-01",
    "2019-06-19",
    "2019-07-31",
    "2019-09-18",
    "2019-10-30",
    "2019-12-11",
    # 2020
    "2020-01-29",
    "2020-03-03",
    "2020-03-15",  # emergency cuts
    "2020-04-29",
    "2020-06-10",
    "2020-07-29",
    "2020-09-16",
    "2020-11-05",
    "2020-12-16",
    # 2021
    "2021-01-27",
    "2021-03-17",
    "2021-04-28",
    "2021-06-16",
    "2021-07-28",
    "2021-09-22",
    "2021-11-03",
    "2021-12-15",
    # 2022
    "2022-01-26",
    "2022-03-16",
    "2022-05-04",
    "2022-06-15",
    "2022-07-27",
    "2022-09-21",
    "2022-11-02",
    "2022-12-14",
    # 2023
    "2023-02-01",
    "2023-03-22",
    "2023-05-03",
    "2023-06-14",
    "2023-07-26",
    "2023-09-20",
    "2023-11-01",
    "2023-12-13",
    # 2024
    "2024-01-31",
    "2024-03-20",
    "2024-05-01",
    "2024-06-12",
    "2024-07-31",
    "2024-09-18",
    "2024-11-07",
    "2024-12-18",
    # 2025
    "2025-01-29",
    "2025-03-19",
    "2025-05-07",
    "2025-06-18",
    "2025-07-30",
    "2025-09-17",
    "2025-10-29",
    "2025-12-10",
    # 2026 (published schedule)
    "2026-01-28",
    "2026-03-18",
    "2026-04-29",
    "2026-06-17",
    "2026-07-29",
    "2026-09-16",
    "2026-10-28",
    "2026-12-09",
)


def fomc_dates() -> pd.DatetimeIndex:
    """UTC-midnight DatetimeIndex of scheduled FOMC announcement dates.

    Sorted, includes inter-meeting emergency cuts.
    """
    return pd.to_datetime(list(_FOMC_DATES_STR), utc=True).sort_values()


def _bd_between(a: pd.Timestamp, b: pd.Timestamp) -> int:
    """Business days from a to b (Mon-Fri, tz-naive counting).

    Uses ``numpy.busday_count`` which is deterministic and independent of any
    passed trading-day slice — critical for lookahead / truncation invariance.
    Weekend federal-holiday adjustments are ignored (~9 days/year discrepancy);
    this suffices for the coarse Cieslak et al. "5-day-block" cycle-week
    definition.
    """
    a_d = (
        pd.Timestamp(a).tz_convert("UTC").normalize().date()
        if pd.Timestamp(a).tzinfo
        else pd.Timestamp(a).date()
    )
    b_d = (
        pd.Timestamp(b).tz_convert("UTC").normalize().date()
        if pd.Timestamp(b).tzinfo
        else pd.Timestamp(b).date()
    )
    return int(np.busday_count(a_d, b_d))


def _bd_offset_from_last_fomc(trading_days: pd.DatetimeIndex, fomc: pd.DatetimeIndex) -> np.ndarray:
    """Business-day offset from the most recent FOMC to each trading day.

    For each trading day t, let f be the largest FOMC date <= t. The offset
    is the number of Mon-Fri business days between f and t (0 if t == f,
    1 if t is the next weekday after f, etc). Trading days before the first
    FOMC in the calendar yield NaN.

    Uses calendar-business-day arithmetic (not position in the passed
    ``trading_days`` slice) so that truncating the trading-day series does
    NOT change the answer for the retained rows.
    """
    td = pd.DatetimeIndex(trading_days)
    fm = pd.DatetimeIndex(fomc).sort_values()
    td_ns = td.asi8
    fm_ns = fm.asi8

    # For each td[i], find the largest fomc index j such that fomc[j] <= td[i].
    j_idx = np.searchsorted(fm_ns, td_ns, side="right") - 1
    valid = j_idx >= 0

    out = np.full(len(td_ns), np.nan)
    # Numpy busday_count is vectorized over arrays of dates.
    j_safe = np.where(valid, j_idx, 0)
    last_fomc = fm[j_safe]
    # Convert to naive datetime64[D] for busday_count.
    a_d = np.asarray(pd.DatetimeIndex(last_fomc).tz_convert(None).values, dtype="datetime64[D]")
    b_d = np.asarray(td.tz_convert(None).values, dtype="datetime64[D]")
    counts = np.busday_count(a_d, b_d).astype(float)
    out[valid] = counts[valid]
    return out


def cycle_week(trading_days: pd.DatetimeIndex, fomc: pd.DatetimeIndex | None = None) -> pd.Series:
    """Cieslak-Morse-Vissing-Jorgensen (2019) cycle-week index for each trading day.

    Definitions
    -----------
    Week -1 : the 5 trading days *immediately before* an FOMC announcement.
    Week  0 : the FOMC announcement day and the 4 trading days after it.
    Week +1 : the next 5 trading days.
    Week +2 : the next 5 trading days.
    ...continues until the next FOMC resets to Week -1 / 0.

    The paper's central finding: **even weeks (0, 2, 4) earn positive excess
    returns; odd weeks (-1, +1, +3, +5) earn ~0 or negative**. Mechanism is
    Fed liquidity provision timing / pre-announcement risk premium accrual.

    Trading days before the first FOMC in the supplied calendar return NaN.
    Days late in the sample that are more than 6 * 5 trading days past the
    last FOMC (i.e., would fall past week 5) also return NaN.
    """
    if fomc is None:
        fomc = fomc_dates()
    td = pd.DatetimeIndex(trading_days).sort_values()
    fm = pd.DatetimeIndex(fomc).sort_values()

    bd_from = _bd_offset_from_last_fomc(td, fm)

    # Business-days-to-next-fomc: uses calendar business days (truncation-
    # invariant), NOT positions in the passed trading_days slice.
    td_ns = td.asi8
    fm_ns = fm.asi8
    next_j = np.searchsorted(fm_ns, td_ns, side="left")
    has_next = next_j < len(fm_ns)
    next_j_safe = np.where(has_next, next_j, 0)
    next_fomc = fm[next_j_safe]
    b_d = np.asarray(td.tz_convert(None).values, dtype="datetime64[D]")
    a_d_next = np.asarray(
        pd.DatetimeIndex(next_fomc).tz_convert(None).values, dtype="datetime64[D]"
    )
    bd_to_next_all = np.busday_count(b_d, a_d_next).astype(float)
    bd_to_next = np.where(has_next, bd_to_next_all, np.nan)

    on_fomc = np.isin(td_ns, fm_ns)

    weeks = np.full(len(td_ns), np.nan)

    # Week 0 (post-FOMC 0..4 trading days).
    m0 = np.isfinite(bd_from) & (bd_from >= 0) & (bd_from <= 4)
    weeks[m0] = 0.0

    # Weeks 1..5 (5-day blocks after week 0).
    for w in range(1, 6):
        lo, hi = 5 * w, 5 * w + 4
        m = np.isfinite(bd_from) & (bd_from >= lo) & (bd_from <= hi)
        weeks[m] = float(w)

    # Week -1 (5 trading days immediately BEFORE next FOMC).
    # Overrides weeks 1..5 for those 5 days. Does NOT override week 0 (the
    # 5 days after an FOMC are more informative than 5-day-till-next-FOMC).
    mask_pre = np.isfinite(bd_to_next) & (bd_to_next > 0) & (bd_to_next <= 5) & (~on_fomc)
    # Only override weeks 1..5; keep week 0 as-is.
    mask_pre = mask_pre & (~np.isclose(weeks, 0.0))
    weeks[mask_pre] = -1.0

    return pd.Series(weeks, index=td, name="cycle_week", dtype=float)


def is_even_week(trading_days: pd.DatetimeIndex, fomc: pd.DatetimeIndex | None = None) -> pd.Series:
    """Boolean series: True in even-weeks-of-the-FOMC-cycle (0, 2, 4).

    This is the Cieslak-Morse-Vissing-Jorgensen (2019) long-side signal.
    Weeks -1, 1, 3, 5 (odd) and NaN (undefined) map to False.
    """
    w = cycle_week(trading_days, fomc)
    return w.isin([0.0, 2.0, 4.0]).astype(bool)


__all__ = [
    "cycle_week",
    "fomc_dates",
    "is_even_week",
]
