"""GeckoTerminal Solana adapter stub — hermetic (qs-dhj)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.gecko_src import GeckoTerminalSource

_OHLCV_JSON = {
    "data": {
        "attributes": {
            "ohlcv_list": [
                [1_700_000_000, 1.0, 1.2, 0.9, 1.1, 1000.0],
                [1_700_086_400, 1.1, 1.3, 1.0, 1.2, 1100.0],
            ]
        }
    }
}


def test_gecko_fetch_bars_from_mock() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "api.geckoterminal.com" in str(request.url)
        return httpx.Response(200, json=_OHLCV_JSON)

    src = GeckoTerminalSource(
        network="solana",
        pool_address="So11111111111111111111111111111111111111112",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    sym = Symbol.parse("crypto.spot.SOL/USDC")
    df = src.fetch_bars(
        sym,
        datetime(2023, 11, 14, tzinfo=UTC),
        datetime(2023, 11, 16, tzinfo=UTC),
    )
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(df) == 2
    assert df["ts"].dt.tz is not None
    assert src.is_sot is False


def test_gecko_requires_pool_address() -> None:
    src = GeckoTerminalSource(network="solana", pool_address="")
    with pytest.raises(ValueError, match="pool_address"):
        src.fetch_bars(
            Symbol.parse("crypto.spot.SOL/USDC"),
            datetime(2023, 1, 1, tzinfo=UTC),
            datetime(2023, 1, 2, tzinfo=UTC),
        )


def test_gecko_empty_payload_returns_empty_frame() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": []}}})

    src = GeckoTerminalSource(
        network="solana",
        pool_address="pool",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    df = src.fetch_bars(
        Symbol.parse("crypto.spot.SOL/USDC"),
        datetime(2023, 1, 1, tzinfo=UTC),
        datetime(2023, 1, 2, tzinfo=UTC),
    )
    assert isinstance(df, pd.DataFrame)
    assert df.empty


def test_gecko_null_data_payload_returns_empty_frame() -> None:
    """JSON ``data: null`` must not crash the fetch (Bugbot #404 finding)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": None})

    src = GeckoTerminalSource(
        network="solana",
        pool_address="pool",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    df = src.fetch_bars(
        Symbol.parse("crypto.spot.SOL/USDC"),
        datetime(2023, 1, 1, tzinfo=UTC),
        datetime(2023, 1, 2, tzinfo=UTC),
    )
    assert df.empty


def test_gecko_returns_empty_when_payload_is_outside_requested_window() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_OHLCV_JSON)

    src = GeckoTerminalSource(
        network="solana",
        pool_address="pool",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    df = src.fetch_bars(
        Symbol.parse("crypto.spot.SOL/USDC"),
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 2, tzinfo=UTC),
    )
    assert df.empty


def test_gecko_rejects_unknown_timeframe() -> None:
    src = GeckoTerminalSource(network="solana", pool_address="pool")
    with pytest.raises(ValueError, match="unsupported timeframe"):
        src.fetch_bars(
            Symbol.parse("crypto.spot.SOL/USDC"),
            datetime(2023, 1, 1, tzinfo=UTC),
            datetime(2023, 1, 2, tzinfo=UTC),
            timeframe="5m",
        )
