"""ETL: pick the right DataSource for a symbol, fetch bars, persist to DuckDB + Parquet."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

import pandas as pd
from loguru import logger

from quant.config import market_config, market_ids
from quant.core.clock import require_tz_aware
from quant.core.symbols import Symbol
from quant.data import registry
from quant.data.base import DataSource
from quant.data.polymarket.source import PolymarketSource
from quant.data.sources.ccxt_src import CCXTSource
from quant.data.sources.cn_stock_src import CNStockSource
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.data.sources.raw_src import RawSource
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.base import BarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.data.storage.parquet_store import ParquetStore

# NOTE: okx currently crashes in this ccxt version (keysort None<str in load_markets).
# Until ccxt is upgraded, pass --exchange coinbase / kucoin (verified working, /USD pairs)
# for crypto fetches; see research/crypto_xs_e2e.py.
DEFAULT_CRYPTO_EXCHANGE = "okx"  # globally accessible, standard BTC/USDT pairs

# name (config/markets/<m>.yaml `data.source`) -> builder(data_cfg) -> DataSource. Adding a
# vendor = one entry here + naming it in a market yaml; no other code change. `raw` is the
# fornax-only default (raises off-host); `eodhd`/`yahoo` stay available as explicit opt-ins.
_SOURCE_BUILDERS: dict[str, Callable[[dict[str, Any]], DataSource]] = {
    "raw": lambda c: RawSource(basis="adjusted" if c.get("adjusted", True) else "raw"),
    "eodhd": lambda c: EODHDEODSource(adjusted=bool(c.get("adjusted", True))),
    "yahoo": lambda c: YahooChartSource(adjusted=bool(c.get("adjusted", True))),
    "ccxt": lambda c: CCXTSource(exchange=str(c.get("exchange", DEFAULT_CRYPTO_EXCHANGE))),
    "jqdata": lambda c: CNStockSource(),
    "polymarket": lambda c: PolymarketSource(),
}

# Intraday timeframes route to the EODHD intraday source + IntradayStore (parquet,
# gitignored) rather than the daily EOD/Yahoo path and the CsvBarStore baseline cache.
_INTRADAY_TIMEFRAMES = frozenset({"1m", "5m", "15m", "30m", "1h"})


def is_intraday(timeframe: str) -> bool:
    return timeframe in _INTRADAY_TIMEFRAMES


def _check_window(timeframe: str, start: datetime, end: datetime | None, *, entry: str) -> None:
    """Frequency-split window discipline (qs-eeg): daily keeps its to_utc boundary
    normalization at the callers (naive = UTC calendar date, unambiguous), but an
    intraday window must be explicitly tz-aware — a naive minute stamp is ambiguous."""
    if not is_intraday(timeframe):
        return
    require_tz_aware(start, context=f"{entry}(timeframe={timeframe!r}) start")
    if end is not None:
        require_tz_aware(end, context=f"{entry}(timeframe={timeframe!r}) end")


def register_default_sources() -> None:
    """Install the per-market default bar sources into the registry, read from config.

    The source map is file-driven: each ``config/markets/<market>.yaml`` declares a
    ``data.source`` (resolved via :data:`_SOURCE_BUILDERS`), so switching a market's vendor
    is a yaml edit, not a code change. Fornax is the single source of truth — us/fx/crypto
    default to ``raw`` (reads the fornax raw store; **raises off-host**, no silent vendor
    fallback), cn to ``jqdata``. EODHD is never a default here: it is opt-in only (CI's
    ``ensure_remote_baseline`` and the archiver construct it explicitly).

    NOT the project research priority. This registry backs only the local/interactive plane
    (``quant ingest`` / :func:`load_bars`). Bulk research enters through
    :func:`quant.data.panel.ohlcv_panels` (also lake-only) — see CLAUDE.md
    "Storage & data access".

    Idempotent and non-clobbering: an explicit prior registration for a market is left in
    place, so this can be called lazily on every ``default_source_for``. Markets whose yaml
    has no ``data.source`` are skipped (no bars default registered).

    This is the sole production writer of ``(market, "bars")`` into
    :mod:`quant.data.registry` — adapters must not self-register."""
    for market in market_ids():
        if registry.is_registered(market, "bars"):
            continue
        data_cfg = market_config(market).get("data")
        if not data_cfg or "source" not in data_cfg:
            continue
        name = data_cfg["source"]
        builder = _SOURCE_BUILDERS.get(name)
        if builder is None:
            raise ValueError(
                f"market {market}: unknown data.source {name!r} in config/markets/"
                f"{market.replace('.', '_')}.yaml (known: {sorted(_SOURCE_BUILDERS)})"
            )
        registry.register(
            market,
            "bars",
            (lambda b=builder, c=data_cfg: b(c)),  # type: ignore[misc]
        )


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
    _check_window(timeframe, start, end, entry="ingest")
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
    _check_window(timeframe, start, end, entry="load_bars")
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
