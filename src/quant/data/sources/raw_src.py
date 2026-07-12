"""RawSource — the raw-only default bar source (fornax is the single source of truth).

The registry default for raw-backed markets (``us.stock`` / ``fx.spot`` / ``crypto.spot``).
It reads ONLY the fornax raw store (via :func:`quant.data.raw.raw_bars`) and derives canonical bars on read. It deliberately has **no live-vendor fallback**:

* **on fornax** the raw store (``~/workspace/zc/data_lake`` or ``$QUANT_RAW_ROOT``) is present →
  returns the archived, adjusted, survivorship-free series;
* **off fornax** (local / cloud CI without the raw store) the exchange dir is absent →
  :func:`quant.data.raw.raw_has_exchange` is false and this **raises**
  :class:`RawUnavailableError` rather than silently reaching a vendor. Fornax is the single
  source of truth; EODHD is touched only by the archiver and by explicit opt-in paths
  (``ensure_remote_baseline`` for CI), never by this default.

The per-symbol raw exchange + code are derived from
:func:`quant.data.sources.eodhd_intraday_src.eodhd_code` (``us.stock.AAPL -> AAPL.US`` →
``US``/``AAPL``; ``crypto.spot.BTC/USDT -> BTC-USD.CC`` → ``CC``/``BTC-USD``;
``fx.spot.EURUSD -> EURUSD.FOREX`` → ``FOREX``/``EURUSD``).

A raw store that IS present but has no series for a symbol returns an empty frame (a normal
"no data for this instrument"), distinct from :class:`RawUnavailableError` (wrong host).
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.raw import raw_bars, raw_has_exchange
from quant.data.sources.eodhd_intraday_src import eodhd_code


class RawUnavailableError(RuntimeError):
    """Raised when the fornax raw store is not reachable on this host (fail loud, don't degrade)."""


class RawSource(DataSource):
    """Raw-only bar source: reads the fornax raw store, raises off-host (no vendor fallback)."""

    name = "raw"
    supported_markets = ("us.stock", "fx.spot", "crypto.spot")

    def __init__(self, *, basis: str = "adjusted", raw_root: str | None = None) -> None:
        self.basis = basis
        self.raw_root = raw_root

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(
                f"RawSource is a daily EOD zone (1d); got {timeframe!r}. "
                "Intraday routes through EODHDIntradaySource, not the raw default."
            )
        code_full = eodhd_code(symbol)  # raises for markets with no raw mapping (e.g. cn.stock)
        code, _, exchange = code_full.rpartition(".")
        if not raw_has_exchange(exchange, root=self.raw_root):
            raise RawUnavailableError(
                f"fornax raw not reachable for {symbol} (exchange {exchange!r}) on this host — "
                "run via scripts/fornax where the raw lives, or pass an explicit source "
                "(e.g. EODHDEODSource) to opt into a live vendor."
            )
        return raw_bars(
            exchange,
            code,
            root=self.raw_root,
            basis=self.basis,  # type: ignore[arg-type]
            start=start,
            end=end,
        )
