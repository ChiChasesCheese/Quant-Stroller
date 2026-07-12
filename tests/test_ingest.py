"""Tests for ingest orchestration — uses a stub DataSource so no network needed."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.config import market_config
from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.ingest import default_source_for, ingest, load_bars
from quant.data.sources.ccxt_src import CCXTSource
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.data.storage.duckdb_store import DuckDBStore


class _StubSource(DataSource):
    name = "stub"
    supported_markets = ("us.stock", "crypto.spot")

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        idx = pd.date_range(start, end, freq="D", tz="UTC")[:5]
        return pd.DataFrame(
            {
                "ts": idx,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 1000,
            }
        )


def test_default_source_us_stock() -> None:
    s = default_source_for(Symbol.parse("us.stock.AAPL"))
    assert isinstance(s, YahooChartSource)


def test_default_source_fx_spot() -> None:
    # FX routes through the same Yahoo v8 chart source as us.stock.
    s = default_source_for(Symbol.parse("fx.spot.EURUSD=X"))
    assert isinstance(s, YahooChartSource)


def test_market_config_fx_spot_loads() -> None:
    # The new fx market resolves via the `.`→`_` rule to config/markets/fx_spot.yaml.
    cfg = market_config("fx.spot")
    assert cfg["market"] == "fx.spot"
    assert cfg["calendar"] == "24x5"


def test_default_source_crypto_defaults_to_eodhd() -> None:
    # Unified data plane: crypto.spot bars default to EODHD (same vendor as the fornax CC
    # lake), not CCXT. CCXT stays the execution venue and the explicit --exchange opt-in.
    s = default_source_for(Symbol.parse("crypto.spot.BTC/USDT"))
    assert isinstance(s, EODHDEODSource)


def test_default_source_crypto_exchange_override_opts_into_ccxt() -> None:
    # Passing an explicit exchange is the deliberate CCXT escape hatch — it overrides the
    # EODHD default and rebuilds a CCXTSource on that venue (works even though the default
    # is no longer CCXT).
    s = default_source_for(Symbol.parse("crypto.spot.BTC/USDT"), crypto_exchange="kraken")
    assert isinstance(s, CCXTSource)
    assert s.exchange == "kraken"


def test_default_source_crypto_perp_stays_ccxt() -> None:
    # Perps have no EODHD spot-priced series, so their data plane stays on CCXT.
    s = default_source_for(Symbol.parse("crypto.perp.BTC/USDT:USDT"))
    assert isinstance(s, CCXTSource)


def test_default_source_routes_through_registry() -> None:
    # Prove default_source_for is on the registry dispatch path (not a hardcoded
    # if/else): an explicit registration for a market wins over the builtin default.
    from quant.data import registry

    sentinel = _StubSource()
    registry.clear()
    registry.register("us.stock", "bars", lambda: sentinel)
    try:
        assert default_source_for(Symbol.parse("us.stock.AAPL")) is sentinel
    finally:
        registry.clear()


def test_default_source_unknown_market() -> None:
    with pytest.raises(ValueError):
        default_source_for(Symbol(market="mars", kind="stock", code="X"))


def test_ingest_persists_to_duckdb(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = DuckDBStore(path=tmp_path / "t.duckdb")
    sym = Symbol.parse("us.stock.AAPL")
    df = ingest(
        sym,
        start=datetime(2024, 1, 2, tzinfo=UTC),
        end=datetime(2024, 1, 10, tzinfo=UTC),
        source=_StubSource(),
        duck=store,
    )
    assert not df.empty
    read = store.read_bars(sym, "1d")
    assert len(read) == len(df)
    store.close()


class _RecordingSource(DataSource):
    """Returns one midnight-UTC daily bar per calendar day in [start, end] and
    records every range it was asked to fetch, so tests can assert cache behavior."""

    name = "recording"
    supported_markets = ("us.stock",)

    def __init__(self) -> None:
        self.calls: list[tuple[datetime, datetime]] = []

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        self.calls.append((start, end))
        idx = pd.date_range(start, end, freq="D", tz="UTC").normalize()
        return pd.DataFrame(
            {"ts": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
        )


def test_load_bars_is_incremental(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = DuckDBStore(path=tmp_path / "cache.duckdb")
    sym = Symbol.parse("us.stock.AAPL")
    src = _RecordingSource()
    jan = lambda d: datetime(2024, 1, d, tzinfo=UTC)  # noqa: E731

    # 1) cold cache → one fetch for the whole window
    df1 = load_bars(sym, start=jan(1), end=jan(10), source=src, store=store)
    assert len(src.calls) == 1
    assert len(df1) == 10

    # 2) identical window → cache hit, zero new fetches
    df2 = load_bars(sym, start=jan(1), end=jan(10), source=src, store=store)
    assert len(src.calls) == 1
    assert len(df2) == 10

    # 3) extend the tail → only the tail gap is fetched, not the whole window
    df3 = load_bars(sym, start=jan(1), end=jan(20), source=src, store=store)
    assert len(src.calls) == 2
    tail_lo, tail_hi = src.calls[1]
    assert tail_lo == jan(10)  # gap starts at prior max, not at jan(1)
    assert tail_hi == jan(20)
    assert len(df3) == 20
    store.close()


def test_load_bars_persists_across_store_instances(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Proves the cross-run cache property: a fresh CsvBarStore on the same on-disk
    # root (as a new cloud run would see after checking out the data-cache branch)
    # reuses persisted bars instead of re-fetching.
    root = tmp_path / "market_data"
    sym = Symbol.parse("us.stock.AAPL")
    jan = lambda d: datetime(2024, 1, d, tzinfo=UTC)  # noqa: E731

    src1 = _RecordingSource()
    df1 = load_bars(sym, start=jan(1), end=jan(10), source=src1, store=CsvBarStore(root=root))
    assert len(src1.calls) == 1
    assert len(df1) == 10
    assert (root / "us" / "stock" / "AAPL" / "1d" / "bars.csv").exists()

    # new run, fresh store instance, same root → cache hit, zero network
    src2 = _RecordingSource()
    df2 = load_bars(sym, start=jan(1), end=jan(10), source=src2, store=CsvBarStore(root=root))
    assert len(src2.calls) == 0
    assert len(df2) == 10

    # new run, extend tail → only the gap is fetched
    src3 = _RecordingSource()
    df3 = load_bars(sym, start=jan(1), end=jan(20), source=src3, store=CsvBarStore(root=root))
    assert len(src3.calls) == 1
    assert src3.calls[0][0] == jan(10)
    assert len(df3) == 20


class _LateListingSource(DataSource):
    """Returns bars only from 2024-01-05 onward, whatever ``start`` is requested —
    simulates a window whose start predates the first available bar (weekend/pre-listing)."""

    name = "late"
    supported_markets = ("us.stock",)

    def __init__(self) -> None:
        self.calls: list[tuple[datetime, datetime]] = []

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        self.calls.append((start, end))
        first = datetime(2024, 1, 5, tzinfo=UTC)
        idx = pd.date_range(max(start, first), end, freq="D", tz="UTC").normalize()
        if len(idx) == 0:
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
        return pd.DataFrame(
            {"ts": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
        )


def test_load_bars_no_deadzone_refetch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # start (jan 1) predates the first available bar (jan 5). With data-span gap logic
    # the head [jan1, jan5] looks unfetched forever; envelope tracking fetches it once.
    store = DuckDBStore(path=tmp_path / "dz.duckdb")
    sym = Symbol.parse("us.stock.AAPL")
    jan = lambda d: datetime(2024, 1, d, tzinfo=UTC)  # noqa: E731

    src = _LateListingSource()
    load_bars(sym, start=jan(1), end=jan(10), source=src, store=store)
    assert len(src.calls) == 1
    load_bars(sym, start=jan(1), end=jan(10), source=src, store=store)
    assert len(src.calls) == 1  # no dead-zone re-fetch despite data starting at jan 5
    store.close()
