"""Tests for ingest orchestration — uses a stub DataSource so no network needed."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.ingest import default_source_for, ingest
from quant.data.sources.ccxt_src import CCXTSource
from quant.data.sources.yfinance_src import YFinanceSource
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
                "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1000,
            }
        )


def test_default_source_us_stock() -> None:
    s = default_source_for(Symbol.parse("us.stock.AAPL"))
    assert isinstance(s, YFinanceSource)


def test_default_source_crypto() -> None:
    s = default_source_for(Symbol.parse("crypto.spot.BTC/USDT"))
    assert isinstance(s, CCXTSource)


def test_default_source_unknown_market() -> None:
    with pytest.raises(ValueError):
        default_source_for(Symbol(market="mars", kind="stock", code="X"))


def test_ingest_persists_to_duckdb(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = DuckDBStore(path=tmp_path / "t.duckdb")
    sym = Symbol.parse("us.stock.AAPL")
    df = ingest(
        sym,
        start=datetime(2024, 1, 2, tzinfo=timezone.utc),
        end=datetime(2024, 1, 10, tzinfo=timezone.utc),
        source=_StubSource(),
        duck=store,
    )
    assert not df.empty
    read = store.read_bars(sym, "1d")
    assert len(read) == len(df)
    store.close()
