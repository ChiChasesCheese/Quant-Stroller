"""Polymarket 日频 bars source — close = YES token 概率 ∈ [0,1]。

语义与其它 DataSource 的差异(调用方必读):
* close 是概率不是价格;NO 腿 = 1 - close,不设独立 symbol;
* volume 恒 0.0 —— /prices-history 无逐日量(逐笔量在 data-api,归 L0 archiver);
* resolved 市场走 interval=max(12h/日粒度全史),active 市场按窗取数;
* symbol 生命周期短(结算即死),audit_bars 的 staleness/量检查对本市场语义不适用。"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.polymarket.api import fetch_market_by_slug, fetch_price_history

_COLS = ["ts", "open", "high", "low", "close", "volume"]


class PolymarketSource(DataSource):
    name = "polymarket"
    supported_markets = ("polymarket.binary",)

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if symbol.market_full not in self.supported_markets:
            raise ValueError(f"PolymarketSource only serves polymarket.binary, got {symbol}")
        if timeframe != "1d":
            raise ValueError(f"PolymarketSource is daily-only (1d), got {timeframe!r}")
        meta = fetch_market_by_slug(symbol.code, timeout=self.timeout)
        if meta is None:
            return _empty()
        px = fetch_price_history(
            str(meta["token_id_yes"]),
            resolved=bool(meta["closed"]),
            fidelity_minutes=720,
            start=start,
            end=end,
            timeout=self.timeout,
        )
        if px.empty:
            return _empty()
        daily = px.set_index("ts")["price"].resample("1D")
        out = pd.DataFrame(
            {
                "open": daily.first(),
                "high": daily.max(),
                "low": daily.min(),
                "close": daily.last(),
            }
        ).dropna()
        out["volume"] = 0.0
        out = out.reset_index().rename(columns={"index": "ts"})
        lo = (
            pd.Timestamp(start).tz_convert("UTC") if start.tzinfo else pd.Timestamp(start, tz="UTC")
        )
        hi = pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
        out = out[(out["ts"] >= lo) & (out["ts"] <= hi)]
        return out.sort_values("ts").reset_index(drop=True)[_COLS]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=_COLS)
