"""Insider-transactions typed family: SEC Form 4 events keyed by filing date.

Unlike bars (regular time series), an insider record is an *event*: one
non-derivative transaction line reported by one insider in one SEC filing.
``filing_date`` (the EDGAR acceptance date) is the point-in-time anchor — the
market cannot know a trade before its Form 4 was accepted, which happens 0-2
days after ``transaction_date``. Aligning signals on ``transaction_date``
is lookahead; PIT selection lives in :mod:`quant.data.insider.pit`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

RECORD_COLS = [
    "accession",
    "ticker",
    "issuer_cik",
    "insider_cik",
    "insider_name",
    "form_type",  # "4" or "4/A" (amendment)
    "filing_date",  # EDGAR acceptance date (UTC midnight) — the PIT anchor
    "transaction_date",  # when the insider actually traded (UTC midnight)
    "code",  # SEC transaction code: P (open-market buy), S (sale), ...
    "shares",
    "price",
    "acquired_disposed",  # A / D
]


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


class InsiderSource(ABC):
    name: str = "base"

    @abstractmethod
    def fetch_quarter(self, quarter: str) -> pd.DataFrame:
        """Long-format records (columns = RECORD_COLS) for one quarter, e.g. "2025q1"."""
