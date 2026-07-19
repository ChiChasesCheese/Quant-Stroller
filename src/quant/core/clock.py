"""Market calendar abstraction. Uses exchange_calendars for traditional markets,
treats crypto as 24x7."""

from __future__ import annotations

from datetime import UTC, date, datetime
from functools import lru_cache

import pandas as pd

# timeframe token -> minutes per bar (1d handled specially: one bar per session)
_TF_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60}


def to_utc(value: datetime | str | pd.Timestamp) -> pd.Timestamp:
    """UTC-normalized Timestamp from str / naive / aware input (naive means UTC).

    The window-filter seam every data source shares: bar/store timestamps are
    tz-aware UTC, while research scripts routinely pass naive datetimes or plain
    ``"YYYY-MM-DD"`` strings — comparing the two raises TypeError. Normalize once here.
    """
    ts = pd.Timestamp(value)
    return ts.tz_localize(UTC) if ts.tzinfo is None else ts.tz_convert(UTC)


def require_tz_aware(value: datetime | pd.Timestamp, *, context: str) -> None:
    """Reject a tz-naive datetime with an explanatory TypeError.

    The intraday counterpart of :func:`to_utc` (contract enforcement, qs-eeg):
    at daily grain a naive datetime unambiguously means a UTC calendar date, so
    ``to_utc`` normalizes it; at minute grain a naive timestamp is genuinely
    ambiguous (13:30 in *which* market?), so intraday entry points refuse it
    instead of guessing.
    """
    if value.tzinfo is None:
        raise TypeError(
            f"{context}: got tz-naive datetime {value!r} — minute-grain naive timestamps are "
            "ambiguous, so intraday entry points require an explicit timezone. Pass a tz-aware "
            "datetime, e.g. datetime(..., tzinfo=UTC) or pd.Timestamp(..., tz='UTC')."
        )


def _naive_series_error(context: str) -> TypeError:
    return TypeError(
        f"{context}: tz-naive dates — the contract is tz-aware UTC. Produce dates with "
        "pd.to_datetime(..., utc=True) at the source instead of relying on silent "
        "localization at the store."
    )


def _scalar_naive(value: object) -> bool:
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError):
        return False
    return ts.tzinfo is None


def require_series_tz_aware(values: pd.Series, *, context: str) -> pd.Series:
    """Parse a date/timestamp column, refusing tz-naive values; return it as tz-aware UTC.

    The column-level (write-end) counterpart of :func:`require_tz_aware`: stores whose
    on-disk contract is tz-aware UTC call this before persisting, so a producer that
    dropped its timezone fails loud instead of being silently localized. Any all-aware
    representation is accepted and normalized — a tz-aware dtype, uniform ISO offsets,
    or mixed offsets (e.g. DST-spanning exchange-local stamps, which pandas 2.x parses
    to an object column unless ``utc=True``).
    """
    if isinstance(values.dtype, pd.DatetimeTZDtype):
        return values.dt.tz_convert("UTC")
    if values.dtype.kind == "M":  # datetime64 without tz — naive
        raise _naive_series_error(context)
    try:
        parsed = pd.to_datetime(values)
    except (TypeError, ValueError):
        # pandas refuses mixed tz offsets unless utc=True. Offsets present ⇒ aware input,
        # but a naive value hiding in the mix must still fail loud, not get localized.
        if any(_scalar_naive(v) for v in values.dropna()):
            raise _naive_series_error(context) from None
        return pd.to_datetime(values, utc=True)
    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        return parsed.dt.tz_convert("UTC")
    if parsed.dtype.kind == "M":
        raise _naive_series_error(context)
    # object result (pandas 2.x mixed-offset path): every element must carry a tz
    if any(getattr(v, "tzinfo", None) is None for v in parsed.dropna()):
        raise _naive_series_error(context)
    return pd.to_datetime(values, utc=True)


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


@lru_cache(maxsize=16)
def _equity_session_minutes(calendar: str) -> int:
    """Length of a regular trading session in minutes, from a representative session."""
    cal = _xcal(calendar)
    sess = cal.sessions_in_range("2024-01-02", "2024-01-10")[0]
    delta = cal.session_close(sess) - cal.session_open(sess)
    return int(delta.total_seconds() // 60)


@lru_cache(maxsize=16)
def _sessions_per_year(calendar: str) -> int:
    """Trading sessions in a representative recent full year."""
    return len(_xcal(calendar).sessions_in_range("2024-01-01", "2024-12-31"))


def bars_per_year(calendar: str, timeframe: str) -> int:
    """Number of bars of ``timeframe`` in a year, for annualizing intraday metrics.

    24x7 markets run 1440 min/day x 365; an exchange calendar uses its regular
    session length x sessions/year. ``1d`` returns one bar per session (365 for
    24x7)."""
    if is_24x7(calendar):
        if timeframe == "1d":
            return 365
        return (1440 // _TF_MINUTES[timeframe]) * 365
    if timeframe == "1d":
        return _sessions_per_year(calendar)
    per_session = _equity_session_minutes(calendar) // _TF_MINUTES[timeframe]
    return per_session * _sessions_per_year(calendar)


def daily_periods_per_year(calendar: str) -> int:
    """Annualization constant for **daily** bars, from the market's trading calendar.

    ``24x7`` (crypto) → 365; ``24x5`` (FX, weekday-continuous) → 252; an exchange-calendar
    code → its real sessions/year (XSHG ≈ 243, XNYS ≈ 252). Unknown / unparseable codes fall
    back to 252. The right constant to annualize a daily Sharpe — 252 for crypto badly
    under-states it; 252 for A-shares slightly over-states it."""
    if is_24x7(calendar):
        return 365
    if calendar.lower() in {"24x5", "24/5"}:
        return 252
    try:
        return _sessions_per_year(calendar)
    except Exception:
        return 252


def session_mask(index: pd.DatetimeIndex, calendar: str) -> pd.Series:
    """Boolean Series over ``index``: True where the bar falls inside a trading session.

    Always True for 24x7. For an exchange calendar a bar is in-session when its
    timestamp is an open trading minute — this drops overnight / weekend gaps so
    that downstream return calculations never bridge a non-trading span."""
    if is_24x7(calendar):
        return pd.Series(True, index=index)
    cal = _xcal(calendar)
    flags = [bool(cal.is_open_on_minute(ts)) for ts in index]
    return pd.Series(flags, index=index)
