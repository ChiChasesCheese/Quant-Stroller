"""Verify CCXTSource handles pagination and reshaping. Mocks the ccxt client."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from quant.core.symbols import Symbol
from quant.data.sources.ccxt_src import CCXTSource


def _ohlcv_row(ms: int, price: float) -> list[float]:
    return [ms, price, price + 1, price - 1, price + 0.5, 100.0]


def test_fetch_bars_reshapes_and_dedupes() -> None:
    # Two batches, second batch has an overlapping timestamp that should be deduped.
    batch1 = [_ohlcv_row(1704153600000 + i * 86400000, 100 + i) for i in range(3)]
    batch2 = [_ohlcv_row(1704153600000 + 2 * 86400000, 102)]  # duplicate of last of batch1
    with patch("ccxt.binance") as ex_cls:
        mock = MagicMock()
        mock.fetch_ohlcv.side_effect = [batch1, batch2, []]
        ex_cls.return_value = mock
        src = CCXTSource(exchange="binance")
        df = src.fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"),
            start=datetime(2024, 1, 2, tzinfo=timezone.utc),
            end=datetime(2024, 1, 10, tzinfo=timezone.utc),
            timeframe="1d",
        )
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(df) == 3  # duplicate collapsed
    assert df["ts"].dt.tz is not None


def test_fetch_bars_empty() -> None:
    with patch("ccxt.binance") as ex_cls:
        mock = MagicMock()
        mock.fetch_ohlcv.return_value = []
        ex_cls.return_value = mock
        src = CCXTSource(exchange="binance")
        df = src.fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"),
            start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            end=datetime(2024, 1, 2, tzinfo=timezone.utc),
        )
    assert df.empty


def test_fetch_bars_unsupported_market() -> None:
    with patch("ccxt.binance") as ex_cls:
        ex_cls.return_value = MagicMock()
        src = CCXTSource(exchange="binance")
        with pytest.raises(ValueError):
            src.fetch_bars(
                Symbol.parse("us.stock.AAPL"),
                start=datetime(2024, 1, 1, tzinfo=timezone.utc),
                end=datetime(2024, 1, 2, tzinfo=timezone.utc),
            )


def test_unknown_exchange() -> None:
    with pytest.raises(ValueError):
        CCXTSource(exchange="definitely_not_an_exchange_xyz")
