"""SentimentSource abstract base + the long-format record contract.

A sentiment record is keyed by ``(series_id, date)`` and carries a single
``value``. ``series_id`` is the *canonical* id from
:mod:`quant.data.sentiment.catalog` (``CRYPTO_FNG``, ...), not a vendor symbol -
adapters translate. This mirrors :mod:`quant.data.macro.base` on purpose so the
store / ingest / cache-first machinery is identical across the two families."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

SENTIMENT_COLS = ["series_id", "date", "value"]


def empty_series() -> pd.DataFrame:
    return pd.DataFrame(columns=SENTIMENT_COLS)


class SentimentAccessError(RuntimeError):
    """A sentiment endpoint exists but the current data plan/allowlist can't reach it.

    Raised by paved-but-dormant sources (AAII survey, CNN feed, put/call) so that
    entitling them later is a one-line change, not a new integration - the same
    pattern as :class:`quant.data.macro.base.MacroAccessError`."""


class SentimentSource(ABC):
    """Vendor-agnostic sentiment time-series interface.

    ``fetch`` returns a long-format DataFrame with columns :data:`SENTIMENT_COLS`,
    one row per ``(series_id, date)``, ``date`` tz-aware UTC and sorted ascending.
    Unknown / unsupported series are silently skipped (not an error) so a
    composite source can fill the gap from a fallback."""

    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        series_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """Long-format sentiment records (columns = :data:`SENTIMENT_COLS`) in [start, end]."""
