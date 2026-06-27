"""Structural interface shared by bar stores that back incremental ingest.

``load_bars`` only needs these three methods, so any store that implements them
(DuckDBStore for local query, CsvBarStore for git-persisted cache, a future
R2ParquetStore for intraday) is a drop-in backend — no inheritance required."""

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
