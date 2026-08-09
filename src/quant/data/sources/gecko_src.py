"""GeckoTerminal OHLCV adapter stub — Solana DEX pools (qs-dhj).

**Not SoT.** Optional hermetic / free-tier evaluation seam. Live paid APIs are
never required for tests — inject ``httpx.Client`` with ``MockTransport``.
Not registered in ``ingest._SOURCE_BUILDERS``.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

import httpx
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

_GT_BASE = "https://api.geckoterminal.com/api/v2"
_COLS = ["ts", "open", "high", "low", "close", "volume"]
_TIMEOUT = 20.0


class GeckoTerminalSource(DataSource):
    """Fetch pool OHLCV from GeckoTerminal (free public API; rate-limited)."""

    name = "geckoterminal"
    supported_markets = ("crypto.spot",)
    is_sot: ClassVar[bool] = False

    def __init__(
        self,
        *,
        network: str = "solana",
        pool_address: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        self.network = network
        self.pool_address = pool_address
        self._client = client

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        if not self.pool_address:
            raise ValueError("pool_address is required (main-pool selection is vendor-side)")
        aggregations = {"1d": "day", "1h": "hour", "1m": "minute"}
        if timeframe not in aggregations:
            raise ValueError(f"unsupported timeframe: {timeframe}")
        agg = aggregations[timeframe]
        url = f"{_GT_BASE}/networks/{self.network}/pools/{self.pool_address}/ohlcv/{agg}"
        owned = self._client is None
        cli = self._client or httpx.Client(timeout=_TIMEOUT)
        try:
            try:
                resp = cli.get(url, params={"limit": 1000})
            except httpx.HTTPError as exc:
                raise RuntimeError(f"geckoterminal unreachable: {exc}") from exc
            if resp.status_code >= 400:
                raise RuntimeError(f"geckoterminal HTTP {resp.status_code}: {resp.text[:200]}")
            payload = resp.json() or {}
            data = payload.get("data") or {}
            attributes = data.get("attributes") or {}
            rows = attributes.get("ohlcv_list") or []
            if not rows:
                return empty_bars()
            df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
            df["ts"] = pd.to_datetime(df["ts"], unit="s", utc=True)
            # int64 volume from an int-volume pool cannot hold NaN — see the volume paragraph
            # in quant.data.base.DataSource.
            df["volume"] = pd.to_numeric(df["volume"], errors="coerce").astype("float64")
            start_ts = (
                pd.Timestamp(start).tz_convert("UTC")
                if start.tzinfo
                else pd.Timestamp(start, tz="UTC")
            )
            end_ts = (
                pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
            )
            mask = (df["ts"] >= start_ts) & (df["ts"] <= end_ts)
            out = df.loc[mask, _COLS].sort_values("ts").drop_duplicates("ts")
            return out.reset_index(drop=True)
        finally:
            if owned:
                cli.close()
