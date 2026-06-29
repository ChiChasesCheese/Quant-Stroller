"""CNStockSource — A-share daily bars from the fornax jqdata parquet (``~/dataset/cn_stock``).

The cn data lives read-only on the borrowed fornax box as one parquet per code under
``<root>/daily/price/<code>.parquet`` with columns ``date, open, high, low, close, volume,
factor, paused`` (jqdata). This adapter turns one code into the canonical bars contract:
back-adjusted OHLC (``price * factor`` — the same adjustment the cn factor research uses),
suspended days (``paused != 0``) dropped, daily timestamps floored to UTC midnight so they
key identically to the other daily sources.

Root resolves from the ``root`` arg, else ``$CN_DATASET``, else ``~/dataset/cn_stock``. Built
to run on fornax (where the data is); locally it returns empty for missing codes, and the
unit tests drive it with a fixture parquet so the contract is exercised without the box.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class CNStockSource(DataSource):
    name = "cn_stock_parquet"
    supported_markets = ("cn.stock",)

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(
            root or os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock"))
        )

    def _resolve(self, code: str) -> Path | None:
        """Find the parquet for a code, tolerating the exchange suffix in fornax filenames.

        Local fixtures may be ``000001.parquet``; fornax files are ``000001.XSHE.parquet``
        (XSHE Shenzhen / XSHG Shanghai). A 6-digit A-share code maps to one exchange, so the
        suffixed glob is unambiguous."""
        pdir = self.root / "daily" / "price"
        exact = pdir / f"{code}.parquet"
        if exact.exists():
            return exact
        matches = sorted(pdir.glob(f"{code}.*.parquet"))
        return matches[0] if matches else None

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"CNStockSource is daily-only; got timeframe={timeframe!r}")
        fp = self._resolve(symbol.code)
        if fp is None:
            return pd.DataFrame(columns=_COLUMNS)

        df = pd.read_parquet(fp)
        if "paused" in df.columns:
            df = df[df["paused"] == 0.0]
        factor = df["factor"] if "factor" in df.columns else 1.0
        close = df["close"] * factor
        out = pd.DataFrame(
            {
                "ts": pd.to_datetime(df["date"], utc=True),
                "open": (df["open"] * factor) if "open" in df.columns else close,
                "high": (df["high"] * factor) if "high" in df.columns else close,
                "low": (df["low"] * factor) if "low" in df.columns else close,
                "close": close,
                "volume": df["volume"] if "volume" in df.columns else 0.0,
            }
        )
        out = out.sort_values("ts").reset_index(drop=True)
        mask = (out["ts"] >= pd.Timestamp(start)) & (out["ts"] <= pd.Timestamp(end))
        return out.loc[mask, _COLUMNS].reset_index(drop=True)
