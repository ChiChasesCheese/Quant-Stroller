"""Polymarket daily bars source: close = YES token probability in [0,1].

How the semantics differ from other DataSources (callers must read this):
* close is a probability, not a price; the NO leg = 1 - close and gets no separate symbol;
* volume is always 0.0: /prices-history has no per-day volume (tick-level volume lives in
  data-api and belongs to the raw archiver);
* resolved markets use interval=max (full history at 12h/daily granularity), active markets are
  fetched by window;
* symbols are short-lived (die on resolution), so audit_bars' staleness / volume checks do not
  apply to these markets."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars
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
            return empty_bars()
        px = fetch_price_history(
            str(meta["token_id_yes"]), fidelity_minutes=720, timeout=self.timeout
        )
        if px.empty:
            return empty_bars()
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
