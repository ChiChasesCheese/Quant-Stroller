"""DataSource abstract base class.

All vendor adapters (yfinance, alpaca, ccxt, polygon, tushare, ...) implement this."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol


class DataSource(ABC):
    """Vendor-agnostic market data interface.

    Returned DataFrames always have columns: [ts, open, high, low, close, volume]
    with tz-aware UTC timestamps, sorted ascending."""

    name: str = "base"
    supported_markets: tuple[str, ...] = ()

    def supports(self, symbol: Symbol) -> bool:
        return symbol.market_full in self.supported_markets

    @abstractmethod
    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        """Historical OHLCV bars in [start, end]."""

    async def stream_bars(
        self,
        symbol: Symbol,
        timeframe: str = "1m",
    ) -> AsyncIterator[pd.Series]:
        """Live bar stream. Default: not implemented — subclasses opt in."""
        raise NotImplementedError(f"{self.name} does not support streaming")
        yield  # pragma: no cover — make mypy happy about AsyncIterator
