"""``fx.spot`` bars from the archived IBKR IDEALPRO history — the raw-zone twin of ``IBSource``.

Where :class:`~quant.data.sources.ib_source.IBSource` speaks to a live gateway (and therefore
only runs where one is reachable — IBKR execution lives on chi-mini, not fornax), this source
reads the parquet archive ``research/ib_archive.py --tier fx`` writes and the fornax raw zone
mirrors (``raw/ib/forex``, ~112 IDEALPRO pairs, daily + hourly, MIDPOINT/BID/ASK, 2005→).
All vendor handling lives in :mod:`quant.data.raw_ib` (volume sentinel, dedup, the hourly
start→close label shift); this class is only the :class:`DataSource` face over it.

Explicit construction only, like ``NpzMatrixSource``: ``fx.spot``'s registry default stays
``raw`` (EODHD), so nothing picks this up silently — a study that wants IB quotes says so:

    IbForexSource().fetch_bars(Symbol.parse("fx.spot.EURUSD"), start, end)          # fornax
    IbForexSource(root, field="BID").fetch_bars(..., timeframe="1h")                # explicit
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.raw_ib import Field, ib_forex_bars

_TIMEFRAMES = ("1d", "1h")


class IbForexSource(DataSource):
    """Bars for one IDEALPRO cash pair from the IB raw zone (daily or hourly)."""

    name = "ib_fx"
    supported_markets = ("fx.spot",)

    def __init__(self, root: Path | str | None = None, *, field: Field = "MIDPOINT") -> None:
        self.root = root
        self.field: Field = field

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe not in _TIMEFRAMES:
            raise ValueError(f"IbForexSource supports {_TIMEFRAMES}, got {timeframe!r}")
        if not self.supports(symbol):
            raise ValueError(f"IbForexSource only serves fx.spot, got {symbol}")
        return ib_forex_bars(
            symbol.code,
            timeframe=timeframe,  # type: ignore[arg-type]
            field=self.field,
            root=self.root,
            start=start,
            end=end,
        )
