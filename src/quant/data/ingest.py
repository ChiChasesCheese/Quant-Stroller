"""ETL: pick the right DataSource for a symbol, fetch bars, persist to DuckDB + Parquet."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast

import pandas as pd
from loguru import logger

from quant.core.symbols import Symbol
from quant.data import registry
from quant.data.base import DataSource
from quant.data.polymarket.source import PolymarketSource
from quant.data.sources.ccxt_src import CCXTSource
from quant.data.sources.cn_stock_src import CNStockSource
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.base import BarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.data.storage.parquet_store import ParquetStore

# NOTE: okx currently crashes in this ccxt version (keysort None<str in load_markets).
# Until ccxt is upgraded, pass --exchange coinbase / kucoin (verified working, /USD pairs)
# for crypto fetches; see research/crypto_xs_e2e.py.
DEFAULT_CRYPTO_EXCHANGE = "okx"  # globally accessible, standard BTC/USDT pairs

# Intraday timeframes route to the EODHD intraday source + IntradayStore (parquet,
# gitignored) rather than the daily EOD/Yahoo path and the CsvBarStore baseline cache.
_INTRADAY_TIMEFRAMES = frozenset({"1m", "5m", "15m", "30m", "1h"})


def is_intraday(timeframe: str) -> bool:
    return timeframe in _INTRADAY_TIMEFRAMES


def register_default_sources() -> None:
    """Install the builtin bar sources into the registry keyed by ``(market, "bars")``.

    NOT the project data priority. This registry backs only the local/interactive plane
    (``quant ingest`` / :func:`load_bars` → DuckDB/CsvBarStore). The canonical research
    data plane — mining, ``run_experiment`` gating, deployment — enters through
    :func:`quant.data.panel.ohlcv_panels`, which reads the fornax lake (US/FX/crypto) and
    jqdata (CN); it never touches these Yahoo/CCXT defaults. Don't read this table as
    "us.stock defaults to Yahoo" for research — see CLAUDE.md "Storage & data access".

    Idempotent and non-clobbering: an explicit prior registration for a market is left
    in place, and the defaults are re-installed if the registry was cleared, so this
    can be called lazily on every ``default_source_for`` without surprises.

    YahooChartSource (v8 endpoint) over the yfinance lib for ``us.stock``: no 429s and it
    keys identically to the CsvBarStore baseline cache, so gap-fills don't mix
    vendors into the cache. YFinanceSource stays available as an explicit choice.

    ``crypto.spot`` bars default to :class:`EODHDEODSource` (``adjusted=True``) — the same
    configured paid vendor that feeds the fornax ``CC`` lake, so local/interactive crypto
    reads use one source, not a separate ccxt venue. CCXT is NOT the data default: it stays
    the execution venue (``CCXTBroker``) and the explicit ``--exchange`` opt-in (see
    :func:`default_source_for`). ``crypto.perp`` has no EODHD spot-priced series, so its
    data plane stays on CCXT (perp bars are only reachable via ccxt).
    """
    defaults: dict[str, Callable[[], object]] = {
        "us.stock": YahooChartSource,
        "fx.spot": YahooChartSource,  # same Yahoo v8 chart endpoint (EURUSD=X etc.)
        "crypto.spot": lambda: EODHDEODSource(adjusted=True),  # unified w/ the CC lake vendor
        "crypto.perp": lambda: CCXTSource(exchange=DEFAULT_CRYPTO_EXCHANGE),  # no EODHD perp
        "cn.stock": CNStockSource,  # fornax jqdata parquet (~/dataset/cn_stock), daily
        "polymarket.binary": PolymarketSource,  # 事件市场,日频概率 bars(close∈[0,1])
    }
    for market, factory in defaults.items():
        if not registry.is_registered(market, "bars"):
            registry.register(market, "bars", factory)


def default_source_for(symbol: Symbol, crypto_exchange: str | None = None) -> DataSource:
    register_default_sources()
    if not registry.is_registered(symbol.market_full, "bars"):
        raise ValueError(f"No default data source for {symbol.market_full}")
    source = cast(DataSource, registry.source_for(symbol.market_full, "bars"))
    # An explicit crypto exchange is the deliberate CCXT escape hatch: it overrides the
    # unified EODHD default (see register_default_sources) and rebuilds a CCXTSource on the
    # requested venue. Keyed on the market, not the current source type, so it still opts
    # into ccxt even though crypto.spot no longer defaults to it.
    if crypto_exchange is not None and symbol.market_full in ("crypto.spot", "crypto.perp"):
        source = CCXTSource(exchange=crypto_exchange)
    return source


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
    end = end or datetime.now(tz=UTC)
    source = source or default_source_for(symbol, crypto_exchange=crypto_exchange)
    logger.info(
        "Fetching {} {} {} via {}", symbol, timeframe, f"{start.date()}→{end.date()}", source.name
    )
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


def load_bars(
    symbol: Symbol,
    start: datetime,
    end: datetime | None = None,
    timeframe: str = "1d",
    source: DataSource | None = None,
    store: BarStore | None = None,
    crypto_exchange: str | None = None,
) -> pd.DataFrame:
    """Return bars for [start, end], fetching only the ranges not already in ``store``.

    Incremental cache: looks at what's already stored for (symbol, timeframe) and
    fetches just the *head* gap (before the earliest stored bar) and the *tail* gap
    (after the latest), then reads the full window back from the store. A second
    call over an already-covered range hits zero network — this is what lets repeated
    backtests / 12h agent runs reuse persisted data instead of re-requesting it.

    ``store`` is any :class:`~quant.data.storage.base.BarStore` — DuckDBStore (default,
    local query) or CsvBarStore (git-persisted ``data-cache`` branch for cross-run reuse
    in ephemeral cloud sandboxes).

    Coverage is tracked as a single [min, max] span of *stored bars*, so it assumes the
    stored series is contiguous. That holds when callers extend monotonically outward
    (same/earlier ``start``, only-advancing ``end`` — the usual "fixed history, append
    new days" pattern). Loading two disjoint windows then a spanning one would leave an
    internal hole unfetched; re-ingest that range explicitly via :func:`ingest`.

    Gap detection uses the store's recorded *requested* envelope (``fetched_envelope``),
    not the data span, so a window whose edges fall on non-trading days — before the first
    bar or after the last — is fetched once and then served zero-network. ``record_fetch``
    extends that envelope after each call.
    """
    end = end or datetime.now(tz=UTC)
    store = store or DuckDBStore()
    have_min, have_max = store.fetched_envelope(symbol, timeframe)

    gaps: list[tuple[datetime, datetime]] = []
    if have_min is None or have_max is None:
        gaps.append((start, end))
    else:
        if start < have_min:
            gaps.append((start, have_min))
        if end > have_max:
            gaps.append((have_max, end))

    if gaps:
        source = source or default_source_for(symbol, crypto_exchange=crypto_exchange)
        for lo, hi in gaps:
            logger.info("Cache miss {} {}: fetching {}→{}", symbol, timeframe, lo.date(), hi.date())
            fetched = source.fetch_bars(symbol, start=lo, end=hi, timeframe=timeframe)
            if not fetched.empty:
                store.write_bars(symbol, timeframe, fetched)
        store.record_fetch(symbol, timeframe, start, end)
    else:
        logger.debug("Cache hit {} {} {}→{}", symbol, timeframe, start.date(), end.date())

    return store.read_bars(symbol, timeframe, start=start, end=end)
