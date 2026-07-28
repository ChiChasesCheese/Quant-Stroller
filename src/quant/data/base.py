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
    with tz-aware UTC timestamps, sorted ascending.

    **Timestamp convention (bar 时刻, see CONTEXT.md)**: ``ts`` MUST be the bar's
    **close** time, and the bar covers the left-open/right-closed interval
    ``(start, end]``. This mirrors NautilusTrader's own contract: sorting and
    look-ahead prevention are keyed on ``ts_init`` (stable sort) alone, ``ts_init``
    for a bar is defined as the close time (the docs' own stated reason is
    "prevents look-ahead bias"), and ``time_bars_interval_type`` defaults to
    ``(start, end]``. Every downstream seam that keys on a bar's timestamp
    (``backtest/book_engine.py``'s ``targets[code].get(int(bar.ts_event))``,
    ``backtest/nautilus_engine.py``'s ``ts = bar.ts_event``, the panel index built
    from ``ts``) assumes this — a vendor whose native timestamp marks the bar's
    *open* instead must be normalized to close time inside the adapter's
    ``fetch_bars``, not left for a downstream reader to guess at. Do not assume a
    new vendor already conforms: verify from its documented API contract, and if
    it does not, shift here (see ``tests/data/test_bar_timestamp_convention.py``,
    parametrized per adapter, for the current per-vendor state — several are
    undocumented/unverified passthroughs, which is a known gap, not a silent
    "probably fine")."""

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
        """Historical OHLCV bars in [start, end], ``ts`` = bar close time (see class
        docstring for the full convention and its Nautilus ``ts_init`` rationale)."""

    async def stream_bars(
        self,
        symbol: Symbol,
        timeframe: str = "1m",
    ) -> AsyncIterator[pd.Series]:
        """Live bar stream. Default: not implemented — subclasses opt in."""
        raise NotImplementedError(f"{self.name} does not support streaming")
        yield  # pragma: no cover — make mypy happy about AsyncIterator
