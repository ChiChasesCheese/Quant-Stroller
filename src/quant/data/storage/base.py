"""Structural interface shared by bar stores that back incremental ingest.

``load_bars`` only needs these methods, so any store that implements them
(DuckDBStore for local query, CsvBarStore for git-persisted cache, a future
R2ParquetStore for intraday) is a drop-in backend — no inheritance required.

``fetched_envelope`` / ``record_fetch`` track the *requested* date span (not the
stored-data span) so a window whose edges fall on non-trading days — before the
first bar or after the last — isn't re-fetched every call. Stores that don't
implement them can fall back to ``coverage``."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

import pandas as pd

from quant.core.symbols import Symbol


class BarStore(Protocol):
    def coverage(
        self, symbol: Symbol, timeframe: str
    ) -> tuple[datetime | None, datetime | None]: ...

    def read_bars(
        self,
        symbol: Symbol,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame: ...

    def write_bars(self, symbol: Symbol, timeframe: str, df: pd.DataFrame) -> int: ...

    def fetched_envelope(
        self, symbol: Symbol, timeframe: str
    ) -> tuple[datetime | None, datetime | None]: ...

    def record_fetch(
        self, symbol: Symbol, timeframe: str, start: datetime, end: datetime
    ) -> None: ...
