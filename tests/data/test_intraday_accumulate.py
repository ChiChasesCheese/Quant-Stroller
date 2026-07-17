"""Intraday forward-accumulation routine: incrementally grow IntradayStore depth."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.intraday_accumulate import accumulate
from quant.data.storage.intraday_store import IntradayStore

_FREQ = {"1m": "1min", "5m": "5min", "1h": "1h"}


class _FakeIntradaySource(DataSource):
    name = "fake_intraday"
    supported_markets = ("crypto.spot",)

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "5m"
    ) -> pd.DataFrame:
        idx = pd.date_range(start, end, freq=_FREQ[timeframe], tz="UTC", inclusive="left")
        if len(idx) == 0:
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
        px = 100.0 + np.arange(len(idx)) * 0.01
        return pd.DataFrame(
            {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1.0}
        )


def test_accumulate_persists_and_reports_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    cov = accumulate(
        ["crypto.spot.BTC/USDT"],
        ["5m"],
        now=datetime(2026, 6, 1, tzinfo=UTC),
        lookback_days=2,
        store=store,
        source=_FakeIntradaySource(),
    )
    assert len(cov) == 1
    assert cov[0].symbol == "crypto.spot.BTC/USDT"
    assert cov[0].timeframe == "5m"
    assert cov[0].rows > 0
    assert cov[0].start is not None and cov[0].end is not None


def test_accumulate_extends_forward_on_rerun(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    src = _FakeIntradaySource()
    sym, tf = "crypto.spot.BTC/USDT", "5m"
    day1 = datetime(2026, 6, 1, tzinfo=UTC)
    accumulate([sym], [tf], now=day1, lookback_days=2, store=store, source=src)
    rows1 = store.read_bars(Symbol.parse(sym), tf).shape[0]

    cov2 = accumulate(
        [sym], [tf], now=day1 + timedelta(days=2), lookback_days=2, store=store, source=src
    )
    rows2 = cov2[0].rows
    # forward accumulation: a later run extends coverage and adds rows
    assert rows2 > rows1
    assert cov2[0].end >= day1


def test_accumulate_handles_multiple_symbols_and_timeframes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = IntradayStore(root=tmp_path)
    cov = accumulate(
        ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT"],
        ["5m", "1h"],
        now=datetime(2026, 6, 1, tzinfo=UTC),
        lookback_days=1,
        store=store,
        source=_FakeIntradaySource(),
    )
    assert len(cov) == 4  # 2 symbols x 2 timeframes
    assert {c.timeframe for c in cov} == {"5m", "1h"}
