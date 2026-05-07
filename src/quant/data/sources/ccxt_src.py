"""ccxt-based crypto data source (150+ exchanges, unified API)."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource


class CCXTSource(DataSource):
    name = "ccxt"
    supported_markets = ("crypto.spot", "crypto.perp")

    def __init__(self, exchange: str = "binance", sandbox: bool = False) -> None:
        import ccxt

        klass = getattr(ccxt, exchange, None)
        if klass is None:
            raise ValueError(f"Unknown ccxt exchange: {exchange}")
        self._ex = klass({"enableRateLimit": True})
        if sandbox and hasattr(self._ex, "set_sandbox_mode"):
            self._ex.set_sandbox_mode(True)
        self.exchange = exchange

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        pair = symbol.code  # e.g. 'BTC/USDT'
        since = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
        end_ms = int(end.replace(tzinfo=timezone.utc).timestamp() * 1000)

        rows: list[list[float]] = []
        cursor = since
        limit = 1000
        while cursor < end_ms:
            batch = self._ex.fetch_ohlcv(pair, timeframe=timeframe, since=cursor, limit=limit)
            if not batch:
                break
            rows.extend(batch)
            last_ts = batch[-1][0]
            if last_ts <= cursor:
                break
            cursor = last_ts + 1

        if not rows:
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])

        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        end_ts = pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
        df = df[df["ts"] <= end_ts]
        return df.drop_duplicates(subset=["ts"]).sort_values("ts").reset_index(drop=True)
