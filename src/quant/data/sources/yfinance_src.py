"""yfinance-based data source for US equities (free, rate-limited)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource

_TF_MAP = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "60m",
    "1d": "1d",
    "1w": "1wk",
}


class YFinanceSource(DataSource):
    name = "yfinance"
    supported_markets = ("us.stock",)

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        import yfinance as yf

        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        interval = _TF_MAP.get(timeframe)
        if interval is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")

        df = yf.download(
            symbol.code,
            start=start,
            end=end,
            interval=interval,
            auto_adjust=False,
            progress=False,
            threads=False,
        )
        if df is None or df.empty:
            return self._empty()

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        df = df.rename(
            columns={
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Adj Close": "adj_close",
                "Volume": "volume",
            }
        )
        df.index.name = "ts"
        df = df.reset_index()
        if df["ts"].dt.tz is None:
            df["ts"] = df["ts"].dt.tz_localize("UTC")
        else:
            df["ts"] = df["ts"].dt.tz_convert("UTC")
        cols = ["ts", "open", "high", "low", "close", "volume"]
        return df[cols].sort_values("ts").reset_index(drop=True)

    @staticmethod
    def _empty() -> pd.DataFrame:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
