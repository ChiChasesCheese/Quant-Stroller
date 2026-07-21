"""``OpenBBSource`` — thin DataSource adapter over OpenBB equity/price routes.

Intraday (``5m``) via ``provider=yfinance`` is zero-key and useful for short-horizon
research, but Yahoo retains only ~60 trading days of minute bars — archive forward
into ``raw/openbb/yfinance/equity_5m/`` (see ``OPENBB_YF_5M_DATASET``); do not expect
multi-year backfill.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.openbb.client import require_openbb
from quant.data.openbb.map_symbol import to_provider_symbol
from quant.data.openbb.to_bars import empty_bars, to_bars

FetchFn = Callable[..., pd.DataFrame]

# yfinance intraday history depth (calendar days of retained bars). Empirically ~60d
# for 5m (probe 2026-07-18: SPY → 3042 rows). Forward-archive; cannot backfill older.
YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS = 60

# Promoted archive dataset stem under raw/openbb/yfinance/.
OPENBB_YF_5M_DATASET = "equity_5m"


class OpenBBSource(DataSource):
    """Opt-in bars source. Never the default ``data.source`` for us/fx/crypto/cn."""

    name = "openbb"
    supported_markets = ("us.stock", "us.etf", "fx.spot", "crypto.spot")

    def __init__(
        self,
        provider: str = "yfinance",
        *,
        route: str = "equity.price.historical",
        fetch_fn: FetchFn | None = None,
    ) -> None:
        self.provider = provider
        self.route = route
        self._fetch_fn = fetch_fn

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        ticker = to_provider_symbol(symbol, provider=self.provider)
        raw = self._fetch(
            symbol=ticker,
            start=start,
            end=end,
            timeframe=timeframe,
        )
        if raw is None or raw.empty:
            return empty_bars()
        return to_bars(raw)

    def _fetch(
        self,
        *,
        symbol: str,
        start: datetime,
        end: datetime,
        timeframe: str,
    ) -> pd.DataFrame:
        if self._fetch_fn is not None:
            return self._fetch_fn(
                symbol=symbol,
                start=start,
                end=end,
                timeframe=timeframe,
                provider=self.provider,
                route=self.route,
            )
        return _obb_price_historical(
            symbol=symbol,
            start=start,
            end=end,
            timeframe=timeframe,
            provider=self.provider,
        )


def _obb_price_historical(
    *,
    symbol: str,
    start: datetime,
    end: datetime,
    timeframe: str,
    provider: str,
) -> pd.DataFrame:
    obb = require_openbb()
    result: Any = obb.equity.price.historical(
        symbol=symbol,
        start_date=start.date().isoformat(),
        end_date=end.date().isoformat(),
        interval=_interval(timeframe),
        provider=provider,
    )
    if hasattr(result, "to_df"):
        return result.to_df()
    if isinstance(result, pd.DataFrame):
        return result
    raise TypeError(f"unexpected OpenBB result type: {type(result)!r}")


def _interval(timeframe: str) -> str:
    mapping = {
        "1d": "1d",
        "1w": "1wk",
        "1wk": "1wk",
        "1m": "1m",
        "5m": "5m",
        "1h": "1h",
    }
    if timeframe not in mapping:
        raise ValueError(f"unsupported timeframe for OpenBBSource: {timeframe}")
    return mapping[timeframe]
