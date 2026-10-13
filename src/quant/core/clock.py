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


# Default US equity extended-hours window (ET). Overridable via kwargs or market yaml.
_DEFAULT_EXTENDED: dict[str, tuple[str, str, str]] = {
    "XNYS": ("04:00", "20:00", "America/New_York"),
    "NYSE": ("04:00", "20:00", "America/New_York"),
}


def is_session(
    calendar: str,
    ts: datetime | None = None,
    *,
    extended: bool = False,
    extended_open: str | None = None,
    extended_close: str | None = None,
    timezone: str | None = None,
) -> bool:
    """Whether ``ts`` falls inside a trading session for ``calendar``.

    Default is regular trading hours (RTH) via ``exchange_calendars``. Pass
    ``extended=True`` to also include pre/post for calendars that declare an
    extended window (XNYS defaults to 04:00-20:00 America/New_York).
    """
    if is_24x7(calendar):
        return True
    ts = ts or datetime.now(tz=UTC)
    if not extended:
        return bool(_xcal(calendar).is_open_on_minute(ts))
    return bool(
        session_mask(
            pd.DatetimeIndex([pd.Timestamp(ts)]),
            calendar,
            extended=True,
            extended_open=extended_open,
            extended_close=extended_close,
            timezone=timezone,
        ).iloc[0]
    )


def sessions_in_range(calendar: str, start: date, end: date) -> list[date]:
    if is_24x7(calendar):
        import pandas as pd

        return [d.date() for d in pd.date_range(start=start, end=end, freq="D")]
    cal = _xcal(calendar)
    return [s.date() for s in cal.sessions_in_range(start, end)]


@lru_cache(maxsize=16)
def _sessions_per_year(calendar: str) -> int:
    """Trading sessions in a representative recent full year."""
    return len(_xcal(calendar).sessions_in_range("2024-01-01", "2024-12-31"))


@lru_cache(maxsize=16)
def trading_minutes_per_year(calendar: str) -> int:
    """REAL tradeable minutes in a representative recent full year (2024).

    The honest denominator for intraday annualization (the cadence axis, qs-lve.12).
    Counted from the calendar itself rather than ``session_close - session_open``, so
    it is right where the crude difference lies:

    - **midday breaks** — XSHG is 09:30-11:30 + 13:00-15:00 = **240** min/session, not
      the 330 minutes spanned by open→close (a 37.5% over-count, i.e. a ~17% inflated
      annualized Sharpe);
    - **half sessions** — XNYS 2024 had three 13:00 closes (Jul 3, Nov 29, Dec 24), so
      the year is 97_740 minutes, not the nominal 390 x 252 = 98_280.

    ``24x7`` (crypto) is 1440 x 365; ``24x5`` (FX) is 1440 x the weekday session count.
    An unknown calendar **raises** — there is no defensible fallback session length,
    and a guessed one is a fabricated Sharpe."""
    if is_24x7(calendar):
        return 1440 * 365
    if calendar.lower() in {"24x5", "24/5"}:
        return 1440 * daily_periods_per_year(calendar)
    cal = _xcal(calendar)
    return len(cal.minutes_in_range("2024-01-01", "2024-12-31 23:59"))


def bars_per_year(calendar: str, timeframe: str) -> int:
    """Number of bars of ``timeframe`` in a year, for annualizing intraday metrics.

    24x7 markets run 1440 min/day x 365; an exchange calendar uses its REAL tradeable
    minutes (:func:`trading_minutes_per_year` — breaks and half-days included) divided
    by the timeframe. ``1d`` returns one bar per session (365 for 24x7)."""
    if timeframe == "1d":
        return 365 if is_24x7(calendar) else _sessions_per_year(calendar)
    return trading_minutes_per_year(calendar) // _TF_MINUTES[timeframe]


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


def realized_periods_per_year(index: pd.DatetimeIndex) -> int:
    """Annualization constant measured from the bars themselves: bar intervals per calendar
    year (ACT/365.25) over ``index``, rounded to the integer the harness and ledger carry.

    Use this for a panel that has no single exchange calendar, e.g. the union-of-sessions
    index of :func:`quant.data.panel.cross_market_close_panel`. Each market's holidays and
    the Saturday sessions that Asian markets traded until 1989-2001 are all bars on that
    index, so it runs about 280 bars a year. Annualizing it at 252 understates every Sharpe
    by ``sqrt(252/280)`` and mis-scales the DSR benchmark (qs-5sph). Pass the SCORED window
    (the OOS index), since that is the sample the Sharpe and the gate see. The financing
    accrual already uses this calendar time (:func:`quant.core.financing.year_fractions`).
    Raises on fewer than two bars or a zero span: there is no rate to measure."""
    idx = pd.DatetimeIndex(index)
    if len(idx) < 2:
        raise ValueError(f"need >= 2 bars to measure a bar rate, got {len(idx)}")
    years = float((idx[-1] - idx[0]).total_seconds()) / (365.25 * 86400.0)
    if years <= 0:
        raise ValueError("index spans zero time — no bar rate to measure")
    return round((len(idx) - 1) / years)


def session_mask(
    index: pd.DatetimeIndex,
    calendar: str,
    *,
    extended: bool = False,
    extended_open: str | None = None,
    extended_close: str | None = None,
    timezone: str | None = None,
) -> pd.Series:
    """Boolean Series over ``index``: True where the bar falls inside a trading session.

    Always True for 24x7. Default (``extended=False``) is RTH-only via
    ``exchange_calendars.is_open_on_minute`` — byte-identical to the historical
    path so existing backtests do not drift. ``extended=True`` widens the window
    to pre/post on session days (XNYS defaults 04:00-20:00 ET; override with
    ``extended_open`` / ``extended_close`` / ``timezone``).
    """
    if is_24x7(calendar):
        return pd.Series(True, index=index)
    cal = _xcal(calendar)
    if not extended:
        # Keep this branch a pure is_open_on_minute map — RTH byte-level lock.
        flags = [bool(cal.is_open_on_minute(ts)) for ts in index]
        return pd.Series(flags, index=index)
    open_s, close_s, tz = _resolve_extended_window(
        calendar,
        extended_open=extended_open,
        extended_close=extended_close,
        timezone=timezone,
    )
    open_t = _parse_hhmm(open_s)
    close_t = _parse_hhmm(close_s)
    flags = [_in_extended_session(cal, ts, open_t, close_t, tz) for ts in index]
    return pd.Series(flags, index=index)


def _resolve_extended_window(
    calendar: str,
    *,
    extended_open: str | None,
    extended_close: str | None,
    timezone: str | None,
) -> tuple[str, str, str]:
    defaults = _DEFAULT_EXTENDED.get(calendar.upper())
    if defaults is None and (extended_open is None or extended_close is None or timezone is None):
        raise ValueError(
            f"extended session for calendar {calendar!r} needs extended_open/"
            "extended_close/timezone (or a known default like XNYS)"
        )
    d_open, d_close, d_tz = defaults or ("04:00", "20:00", "UTC")
    return (
        extended_open or d_open,
        extended_close or d_close,
        timezone or d_tz,
    )


def _parse_hhmm(value: str) -> tuple[int, int]:
    hour, minute = value.split(":")
    return int(hour), int(minute)


def _in_extended_session(
    cal: object,
    ts: pd.Timestamp,
    open_t: tuple[int, int],
    close_t: tuple[int, int],
    tz: str,
) -> bool:
    """True if ``ts`` is on a calendar session day and inside [open, close) local time."""
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize(UTC)
    local = stamp.tz_convert(tz)
    # Use the exchange-local calendar date — minute_to_session remaps weekends/holidays
    # onto adjacent sessions, which would falsely keep Saturday pre/post bars.
    day = local.normalize().tz_localize(None)
    try:
        if not bool(cal.is_session(day)):  # type: ignore[attr-defined]
            return False
    except Exception:
        return False
    hm = (local.hour, local.minute)
    return open_t <= hm < close_t
