"""US equity options expiry calendar helpers (monthly 3rd Friday)."""

from __future__ import annotations

import pandas as pd


def third_friday(year: int, month: int) -> pd.Timestamp:
    """Monthly equity options expiry (3rd Friday) in America/New_York."""
    d = pd.Timestamp(year=year, month=month, day=1, tz="America/New_York")
    offset = (4 - d.weekday()) % 7  # Friday = 4
    first_fri = d + pd.Timedelta(days=offset)
    return (first_fri + pd.Timedelta(days=14)).normalize()


def expiry_days(index: pd.DatetimeIndex) -> set[pd.Timestamp]:
    """Set of monthly 3rd-Friday normals covering the years present in ``index``."""
    days = {ts.tz_convert("America/New_York").normalize() for ts in index}
    years = {d.year for d in days}
    out: set[pd.Timestamp] = set()
    for y in years:
        for m in range(1, 13):
            out.add(third_friday(y, m))
    return out
