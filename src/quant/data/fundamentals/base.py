"""Fundamentals typed family: point-in-time financial data keyed by filing date.

Unlike bars (regular OHLCV time series), a fundamental record is keyed by
(ticker, concept, period_end, filed_date) — the same fiscal period can be reported
multiple times (as-reported versions), each tagged with the filing date that made
it public. The filed_date is the point-in-time anchor: a value is never knowable
before it was filed."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

RECORD_COLS = [
    "ticker",
    "cik",
    "concept",
    "period_start",
    "period_end",
    "filed_date",
    "value",
    "form",
    "unit",
]


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


class FundamentalSource(ABC):
    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        tickers: list[str],
        concepts: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        """Long-format records (columns = RECORD_COLS), one row per filed value."""
