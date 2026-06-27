"""Alpaca market-data source for US equities (free tier, production-grade)."""

from __future__ import annotations

from datetime import datetime
from typing import cast

import pandas as pd

from quant.config import settings
from quant.core.symbols import Symbol
from quant.data.base import DataSource

_TF_MAP = {
    "1m": "1Min",
    "5m": "5Min",
    "15m": "15Min",
    "1h": "1Hour",
    "1d": "1Day",
}


class AlpacaDataSource(DataSource):
    name = "alpaca"
    supported_markets = ("us.stock", "crypto.spot")

    def __init__(self) -> None:
        cfg = settings()
        if not cfg.alpaca_api_key:
            raise RuntimeError("ALPACA_API_KEY not set in .env")
        from alpaca.data.historical.crypto import CryptoHistoricalDataClient
        from alpaca.data.historical.stock import StockHistoricalDataClient

        self._stock = StockHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_api_secret)
        self._crypto = CryptoHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_api_secret)

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        from alpaca.data.models import BarSet
        from alpaca.data.requests import CryptoBarsRequest, StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        tf_key = _TF_MAP.get(timeframe)
        if tf_key is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        unit_map = {
            "1Min": (1, TimeFrameUnit.Minute),
            "5Min": (5, TimeFrameUnit.Minute),
            "15Min": (15, TimeFrameUnit.Minute),
            "1Hour": (1, TimeFrameUnit.Hour),
            "1Day": (1, TimeFrameUnit.Day),
        }
        amt, unit = unit_map[tf_key]
        tf = TimeFrame(amt, unit)

        if symbol.market_full == "us.stock":
            stock_req = StockBarsRequest(
                symbol_or_symbols=symbol.code, timeframe=tf, start=start, end=end
            )
            resp = self._stock.get_stock_bars(stock_req)
        else:
            crypto_req = CryptoBarsRequest(
                symbol_or_symbols=symbol.code, timeframe=tf, start=start, end=end
            )
            resp = self._crypto.get_crypto_bars(crypto_req)

        df = cast(BarSet, resp).df
        if df is None or df.empty:
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
        df = df.reset_index()
        if "timestamp" in df.columns:
            df = df.rename(columns={"timestamp": "ts"})
        keep = ["ts", "open", "high", "low", "close", "volume"]
        return df[keep].sort_values("ts").reset_index(drop=True)
