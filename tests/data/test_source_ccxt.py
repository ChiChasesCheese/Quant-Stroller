"""Verify CCXTSource handles pagination and reshaping. Mocks the ccxt client."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pandas as pd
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
            start=datetime(2024, 1, 2, tzinfo=UTC),
            end=datetime(2024, 1, 10, tzinfo=UTC),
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
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 1, 2, tzinfo=UTC),
        )
    assert df.empty


def test_fetch_bars_unsupported_market() -> None:
    with patch("ccxt.binance") as ex_cls:
        ex_cls.return_value = MagicMock()
        src = CCXTSource(exchange="binance")
        with pytest.raises(ValueError):
            src.fetch_bars(
                Symbol.parse("us.stock.AAPL"),
                start=datetime(2024, 1, 1, tzinfo=UTC),
                end=datetime(2024, 1, 2, tzinfo=UTC),
            )


def test_unknown_exchange() -> None:
    with pytest.raises(ValueError):
        CCXTSource(exchange="definitely_not_an_exchange_xyz")


def test_okx_ts_is_shifted_from_open_to_close_qs_3jxz() -> None:
    """qs-3jxz: okx's candle ts is empirically OPEN-stamped (research/probes/qs-3jxz_okx_ts_probe.*
    -- a live probe caught OKX returning a still-forming candle timestamped at its own start).
    okx is crypto.perp's only data plane (config/markets/crypto_perp.yaml), a real registry
    default, so this adapter normalizes it to close (open + one bar width) rather than
    excluding it the way an opt-in adapter would be."""
    with patch("ccxt.okx") as ex_cls:
        mock = MagicMock()
        raw_open_ms = 1704153600000  # 2024-01-02T00:00:00Z
        mock.fetch_ohlcv.side_effect = [[[raw_open_ms, 100.0, 101.0, 99.0, 100.5, 10.0]], []]
        mock.parse_timeframe.return_value = 86400  # "1d" in seconds
        ex_cls.return_value = mock
        df = CCXTSource(exchange="okx").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 1, 10, tzinfo=UTC),
            timeframe="1d",
        )
    assert len(df) == 1
    assert df["ts"].iloc[0] == pd.Timestamp("2024-01-03", tz="UTC")  # open + 1 day = close


def test_non_whitelisted_exchange_ts_is_left_unshifted() -> None:
    """binance (or any exchange not on the verified list) keeps the vendor-native ts: shifting
    without verification would be guessing, and ccxt's own issue tracker says exchanges
    disagree on the convention (qs-3jxz)."""
    with patch("ccxt.binance") as ex_cls:
        mock = MagicMock()
        raw_open_ms = 1704153600000  # 2024-01-02T00:00:00Z
        mock.fetch_ohlcv.side_effect = [[[raw_open_ms, 100.0, 101.0, 99.0, 100.5, 10.0]], []]
        ex_cls.return_value = mock
        df = CCXTSource(exchange="binance").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 1, 10, tzinfo=UTC),
            timeframe="1d",
        )
    assert len(df) == 1
    assert df["ts"].iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")  # unshifted
