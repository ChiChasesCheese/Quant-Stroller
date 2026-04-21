"""Market calendar abstraction. Uses exchange_calendars for traditional markets,
treats crypto as 24x7."""

from __future__ import annotations

from datetime import UTC, date, datetime
from functools import lru_cache


@lru_cache(maxsize=8)
def _xcal(code: str):  # type: ignore[no-untyped-def]
    import exchange_calendars as xc  # lazy import

    return xc.get_calendar(code)


def is_24x7(calendar: str) -> bool:
    return calendar.lower() in {"24x7", "24/7", "crypto"}


def is_session(calendar: str, ts: datetime | None = None) -> bool:
    if is_24x7(calendar):
        return True
    ts = ts or datetime.now(tz=UTC)
    return bool(_xcal(calendar).is_open_on_minute(ts))


def sessions_in_range(calendar: str, start: date, end: date) -> list[date]:
    if is_24x7(calendar):
        import pandas as pd

        return [d.date() for d in pd.date_range(start=start, end=end, freq="D")]
    cal = _xcal(calendar)
    return [s.date() for s in cal.sessions_in_range(start, end)]
