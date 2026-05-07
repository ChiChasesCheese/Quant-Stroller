"""ETL: pick the right DataSource for a symbol, fetch bars, persist to DuckDB + Parquet."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
from loguru import logger

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.sources.ccxt_src import CCXTSource
from quant.data.sources.yfinance_src import YFinanceSource
from quant.data.storage.duckdb_store import DuckDBStore
from quant.data.storage.parquet_store import ParquetStore


DEFAULT_CRYPTO_EXCHANGE = "okx"  # globally accessible, standard BTC/USDT pairs


def default_source_for(symbol: Symbol, crypto_exchange: str | None = None) -> DataSource:
    if symbol.market_full == "us.stock":
        return YFinanceSource()
    if symbol.market_full in {"crypto.spot", "crypto.perp"}:
        return CCXTSource(exchange=crypto_exchange or DEFAULT_CRYPTO_EXCHANGE)
    raise ValueError(f"No default data source for {symbol.market_full}")


def ingest(
    symbol: Symbol,
    start: datetime,
    end: datetime | None = None,
    timeframe: str = "1d",
    source: DataSource | None = None,
    duck: DuckDBStore | None = None,
    parquet: ParquetStore | None = None,
    crypto_exchange: str | None = None,
) -> pd.DataFrame:
    end = end or datetime.now(tz=timezone.utc)
    source = source or default_source_for(symbol, crypto_exchange=crypto_exchange)
    logger.info("Fetching {} {} {} via {}", symbol, timeframe, f"{start.date()}→{end.date()}", source.name)
    df = source.fetch_bars(symbol, start=start, end=end, timeframe=timeframe)
    if df.empty:
        logger.warning("No bars returned for {}", symbol)
        return df

    duck = duck or DuckDBStore()
    n = duck.write_bars(symbol, timeframe, df)
    logger.info("Wrote {} rows to DuckDB for {}", n, symbol)

    if parquet is not None:
        parquet.write_bars(symbol, timeframe, df)

    return df
