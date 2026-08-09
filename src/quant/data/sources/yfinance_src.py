"""yfinance-based data source for US equities (free, rate-limited)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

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
            return empty_bars()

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
        out = df[cols].astype({"volume": "float64"})
        # stable sort + keep="last": ties keep yfinance's own row order, so the later copy of a
        # re-sent bar is the one that survives (base.py contract).
        return (
            out.sort_values("ts", kind="stable")
            .drop_duplicates("ts", keep="last")
            .reset_index(drop=True)
        )
