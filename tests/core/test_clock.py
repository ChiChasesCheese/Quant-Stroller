from datetime import UTC, date, datetime

from quant.core.clock import daily_periods_per_year, is_24x7, is_session, sessions_in_range


def test_is_24x7() -> None:
    assert is_24x7("24x7")
    assert is_24x7("24/7")
    assert is_24x7("crypto")
    assert not is_24x7("XNYS")


def test_crypto_always_session() -> None:
    assert is_session("24x7", datetime(2024, 1, 1, 3, 0, tzinfo=UTC))


def test_sessions_in_range_crypto_contiguous() -> None:
    days = sessions_in_range("24x7", date(2024, 1, 1), date(2024, 1, 5))
    assert days == [
        date(2024, 1, 1),
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
        date(2024, 1, 5),
    ]


def test_sessions_in_range_nyse_skips_weekends() -> None:
    # 2024-01-06 is Saturday, 2024-01-07 is Sunday — should be excluded
    days = sessions_in_range("XNYS", date(2024, 1, 5), date(2024, 1, 8))
    assert date(2024, 1, 6) not in days
    assert date(2024, 1, 7) not in days
    assert date(2024, 1, 5) in days  # Friday
    assert date(2024, 1, 8) in days  # Monday


def test_daily_periods_per_year() -> None:
    assert daily_periods_per_year("24x7") == 365  # crypto: every calendar day
    assert daily_periods_per_year("24x5") == 252  # FX: weekday-continuous
    assert daily_periods_per_year("XNYS") == 252  # NYSE 2024 had 252 sessions
    assert 235 <= daily_periods_per_year("XSHG") <= 250  # Shanghai ~243 (lunar holidays)
    assert daily_periods_per_year("not-a-real-calendar") == 252  # unknown -> safe fallback


def test_to_utc_accepts_str_naive_and_aware() -> None:
    """to_utc: str / naive / aware forms are normalized to the same UTC instant (naive is read as
    UTC).

    This is the shared seam for every source's window filtering -- the ts of bars/store is
    tz-aware UTC, while research scripts habitually pass naive datetimes or "YYYY-MM-DD" strings;
    comparing them without normalizing raises TypeError.
    """
    from datetime import UTC, datetime

    import pandas as pd

    from quant.core.clock import to_utc

    expect = pd.Timestamp("2024-01-03", tz="UTC")
    assert to_utc("2024-01-03") == expect
    assert to_utc(datetime(2024, 1, 3)) == expect
    assert to_utc(datetime(2024, 1, 3, tzinfo=UTC)) == expect
    assert str(to_utc(pd.Timestamp("2024-01-03"))) == str(expect)


# --- realized_periods_per_year (qs-5sph) ------------------------------------------------


def test_realized_periods_per_year_measures_the_bars_not_a_calendar() -> None:
    import pandas as pd

    from quant.core.clock import realized_periods_per_year

    days = pd.date_range("1990-01-01", "1999-12-31", freq="D", tz="UTC")
    assert realized_periods_per_year(days) == 365  # 7-day calendar
    assert realized_periods_per_year(days[days.dayofweek < 5]) == 261  # Mon-Fri, no holidays
    assert realized_periods_per_year(days[days.dayofweek < 6]) == 313  # Mon-Sat (TWII to 2001)


def test_realized_periods_per_year_rounds_the_interval_rate() -> None:
    import pandas as pd

    from quant.core.clock import realized_periods_per_year

    # 280 intervals over exactly one ACT/365.25 year -> 280; the harness/ledger carry an int.
    start = pd.Timestamp("2000-01-01", tz="UTC")
    idx = pd.DatetimeIndex([start + pd.Timedelta(days=365.25 * i / 280) for i in range(281)])
    assert realized_periods_per_year(idx) == 280


def test_realized_periods_per_year_refuses_an_unmeasurable_index() -> None:
    import pandas as pd
    import pytest

    from quant.core.clock import realized_periods_per_year

    with pytest.raises(ValueError, match="2 bars"):
        realized_periods_per_year(pd.DatetimeIndex([pd.Timestamp("2020-01-01", tz="UTC")]))
    t = pd.Timestamp("2020-01-01", tz="UTC")
    with pytest.raises(ValueError, match="zero time"):
        realized_periods_per_year(pd.DatetimeIndex([t, t]))
