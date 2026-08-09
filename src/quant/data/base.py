"""DataSource abstract base class.

All vendor adapters (yfinance, alpaca, ccxt, polygon, tushare, ...) implement this."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol

#: The canonical bars schema, in order. Order is load-bearing: the panel builders and
#: ``bars_to_panels`` index positionally in places.
BAR_COLUMNS: tuple[str, ...] = ("ts", "open", "high", "low", "close", "volume")

#: The dtype every bars frame carries, empty or not (see :func:`empty_bars`).
_BAR_DTYPES: dict[str, str] = {
    "ts": "datetime64[ns, UTC]",
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "volume": "float64",
}


def empty_bars() -> pd.DataFrame:
    """The canonical "no bars for this instrument" frame — six columns, **with dtypes**.

    Every adapter used to build this by hand as ``pd.DataFrame(columns=[...])``, which is
    object-dtype throughout: the ``ts`` of an empty result was NOT the ``datetime64[ns, UTC]``
    a populated one carries. That cost two things, and the second is a dated time-bomb:

    * ``df["ts"].dt`` raises ``AttributeError`` on an empty result, so every caller that wants
      ``.dt.tz`` / ``.dt.normalize()`` has to special-case emptiness first;
    * ``pd.concat([empty, populated])`` emits pandas 2's FutureWarning about empty entries
      participating in dtype determination, and is documented to change behavior in a future
      pandas — at which point a mixed concat starts yielding an object-dtype ``ts`` instead of a
      tz-aware one. Every fan-in that concatenates per-symbol frames (which is how every
      cross-sectional panel is built) sits on that.

    One seam so a fifteenth adapter cannot reintroduce the divergence by writing the obvious
    thing. Returns a fresh frame per call — never share a mutable empty.
    """
    return pd.DataFrame({col: pd.Series(dtype=dt) for col, dt in _BAR_DTYPES.items()})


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
