"""LakeSource — the lake-only default bar source (fornax is the single source of truth).

The registry default for lake-backed markets (``us.stock`` / ``fx.spot`` / ``crypto.spot``).
It reads ONLY the fornax L0 lake (via :func:`quant.data.lake.lake_bars`) and derives L1
canonical bars on read. It deliberately has **no live-vendor fallback**:

* **on fornax** the lake (``~/workspace/zc/data_lake`` or ``$QUANT_LAKE_ROOT``) is present →
  returns the archived, adjusted, survivorship-free series;
* **off fornax** (local / cloud CI without the lake) the exchange dir is absent →
  :func:`quant.data.lake.lake_has_exchange` is false and this **raises**
  :class:`LakeUnavailableError` rather than silently reaching a vendor. Fornax is the single
  source of truth; EODHD is touched only by the archiver and by explicit opt-in paths
  (``ensure_remote_baseline`` for CI), never by this default.

The per-symbol lake exchange + code are derived from
:func:`quant.data.sources.eodhd_intraday_src.eodhd_code` (``us.stock.AAPL -> AAPL.US`` →
``US``/``AAPL``; ``crypto.spot.BTC/USDT -> BTC-USD.CC`` → ``CC``/``BTC-USD``;
``fx.spot.EURUSD -> EURUSD.FOREX`` → ``FOREX``/``EURUSD``).

A lake that IS present but has no series for a symbol returns an empty frame (a normal
"no data for this instrument"), distinct from :class:`LakeUnavailableError` (wrong host).
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.lake import lake_bars, lake_has_exchange
from quant.data.sources.eodhd_intraday_src import eodhd_code


class LakeUnavailableError(RuntimeError):
    """Raised when the fornax lake is not reachable on this host (fail loud, don't degrade)."""


class LakeSource(DataSource):
    """Lake-only bar source: reads the fornax lake, raises off-host (no vendor fallback)."""

    name = "lake"
    supported_markets = ("us.stock", "fx.spot", "crypto.spot")

    def __init__(self, *, basis: str = "adjusted", lake_root: str | None = None) -> None:
        self.basis = basis
        self.lake_root = lake_root

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(
                f"LakeSource is a daily EOD zone (1d); got {timeframe!r}. "
                "Intraday routes through EODHDIntradaySource, not the lake default."
            )
        code_full = eodhd_code(symbol)  # raises for markets with no lake mapping (e.g. cn.stock)
        code, _, exchange = code_full.rpartition(".")
        if not lake_has_exchange(exchange, root=self.lake_root):
            raise LakeUnavailableError(
                f"fornax lake not reachable for {symbol} (exchange {exchange!r}) on this host — "
                "run via scripts/fornax where the lake lives, or pass an explicit source "
                "(e.g. EODHDEODSource) to opt into a live vendor."
            )
        return lake_bars(
            exchange,
            code,
            root=self.lake_root,
            basis=self.basis,  # type: ignore[arg-type]
            start=start,
            end=end,
        )
