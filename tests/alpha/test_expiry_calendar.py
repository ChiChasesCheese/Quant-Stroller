"""US monthly options expiry calendar (qs-16q)."""

from __future__ import annotations

import pandas as pd

from quant.alpha.expiry_calendar import expiry_days, third_friday


def test_third_friday_known_dates() -> None:
    assert third_friday(2024, 1).date().isoformat() == "2024-01-19"
    assert third_friday(2024, 3).date().isoformat() == "2024-03-15"


def test_expiry_days_contains_third_fridays() -> None:
    idx = pd.date_range("2024-01-01", periods=90, freq="B", tz="UTC")
    days = expiry_days(idx)
    assert pd.Timestamp("2024-01-19", tz="America/New_York").normalize() in days
    assert pd.Timestamp("2024-02-16", tz="America/New_York").normalize() in days
