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
