"""quant.alpha.fundamental_events — SUE construction + PIT panel contract (synthetic, no network).

The two things that are easy to get wrong and must be pinned: (1) the seasonal-random-walk SUE is
a *year-over-year* surprise standardized by its own trailing dispersion (positive when this quarter
beats the same quarter last year); (2) the daily panel is strictly point-in-time — a value is
visible from its ``filed_date`` and never before, and expires once no fresh filing arrives.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.fundamental_events import monthly_freeze, pit_event_panel, seasonal_sue
from quant.data.fundamentals.base import RECORD_COLS


def _ni_records(ticker: str, period_ends: list[str], values: list[float], lag_days: int = 45):
    """Quarterly NetIncome first-print rows: period ~90d, filed lag_days after period_end."""
    rows = []
    for pe_str, v in zip(period_ends, values, strict=True):
        pe = pd.Timestamp(pe_str, tz="UTC")
        rows.append(
            {
                "ticker": ticker,
                "cik": "0000000001",
                "concept": "NetIncome",
                "period_start": pe - pd.Timedelta(days=90),
                "period_end": pe,
                "filed_date": pe + pd.Timedelta(days=lag_days),
                "value": float(v),
                "form": "10-Q",
                "unit": "USD",
            }
        )
    return pd.DataFrame(rows, columns=RECORD_COLS)


def _quarter_ends(start_year: int, n: int) -> list[str]:
    ends = ["03-31", "06-30", "09-30", "12-31"]
    out: list[str] = []
    y = start_year
    i = 0
    while len(out) < n:
        out.append(f"{y}-{ends[i % 4]}")
        i += 1
        if i % 4 == 0:
            y += 1
    return out


def test_seasonal_sue_is_positive_when_earnings_beat_year_ago() -> None:
    # 4 flat years then a jump in year 5 Q1: the YoY surprise must be strongly positive.
    pes = _quarter_ends(2018, 20)
    vals = [100.0] * 16 + [180.0, 100.0, 100.0, 100.0]  # only the 17th quarter beats YoY
    recs = _ni_records("AAA", pes, vals)
    ev = seasonal_sue(recs)
    ev = ev.set_index("filed_date").sort_index()
    # the standardized surprise for the beat quarter (17th, index 16) is the largest and positive
    assert ev["sue"].max() > 1.0
    assert ev["sue"].idxmax() == recs["filed_date"].iloc[16]


def test_seasonal_sue_negative_when_earnings_miss_year_ago() -> None:
    pes = _quarter_ends(2018, 20)
    vals = [100.0] * 16 + [40.0, 100.0, 100.0, 100.0]  # a YoY miss
    ev = seasonal_sue(_ni_records("BBB", pes, vals))
    assert ev["sue"].min() < -1.0


def test_seasonal_sue_uses_first_print_not_restatement() -> None:
    # same period reported twice: an early low print, a later restated-up print. SUE must be built
    # from the FIRST print (period P1 vs P0 a year earlier), never the restatement.
    pes = _quarter_ends(2018, 8)
    recs = _ni_records("CCC", pes, [100.0] * 8)
    # add a restatement of the last period: same period_end, LATER filed_date, different value.
    # Build it as its own frame (preserves datetime dtypes) so select_duration keeps working.
    restate = _ni_records("CCC", [pes[-1]], [999.0])
    restate["filed_date"] = restate["filed_date"] + pd.Timedelta(days=200)
    recs2 = pd.concat([recs, restate], ignore_index=True)
    ev = seasonal_sue(recs2)
    ev1 = seasonal_sue(recs)
    # the restatement (999) must not create a new event nor change the first-print SUE series
    assert ev["filed_date"].nunique() == ev1["filed_date"].nunique()
    assert 999.0 not in set(recs2.loc[recs2["filed_date"].isin(ev["filed_date"]), "value"])


def test_pit_panel_value_visible_from_filed_date_never_before() -> None:
    dates = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    filed = dates[20]
    events = pd.DataFrame({"ticker": ["ZZ"], "filed_date": [filed], "sue": [2.5]})
    panel = pit_event_panel(events, dates, stale_days=1000)
    assert panel.loc[dates[19], "ZZ"] != panel.loc[dates[19], "ZZ"]  # NaN strictly before filing
    assert panel.loc[filed, "ZZ"] == 2.5  # visible from the filing date
    assert panel.loc[dates[21], "ZZ"] == 2.5  # and held forward


def test_pit_panel_expires_after_stale_days() -> None:
    dates = pd.bdate_range("2020-01-01", periods=120, tz="UTC")
    filed = dates[0]
    events = pd.DataFrame({"ticker": ["ZZ"], "filed_date": [filed], "sue": [1.0]})
    panel = pit_event_panel(events, dates, stale_days=30)
    fresh = dates[(dates - filed).days <= 30]
    stale = dates[(dates - filed).days > 30]
    assert panel.loc[fresh, "ZZ"].notna().all()
    assert panel.loc[stale, "ZZ"].isna().all()


def test_monthly_freeze_holds_month_start_value_within_month() -> None:
    dates = pd.bdate_range("2020-01-01", periods=45, tz="UTC")
    # a value that changes every day; after freeze, all rows in a month equal that month's first day
    panel = pd.DataFrame({"A": np.arange(len(dates), dtype=float)}, index=dates)
    frozen = monthly_freeze(panel)
    jan = frozen[frozen.index.month == 1]
    assert jan["A"].nunique() == 1
    assert jan["A"].iloc[0] == panel.loc[jan.index[0], "A"]


def test_empty_records_yield_empty_events_and_panel() -> None:
    empty = pd.DataFrame(columns=RECORD_COLS)
    ev = seasonal_sue(empty)
    assert list(ev.columns) == ["ticker", "filed_date", "sue"] and ev.empty
    dates = pd.bdate_range("2020-01-01", periods=5, tz="UTC")
    panel = pit_event_panel(ev, dates)
    assert panel.empty or panel.isna().all().all()
