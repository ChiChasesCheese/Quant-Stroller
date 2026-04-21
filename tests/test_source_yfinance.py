"""Verify YFinanceSource reshapes yfinance output correctly. No network — patches yf.download."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.yfinance_src import YFinanceSource


def _mock_yf_df() -> pd.DataFrame:
    idx = pd.DatetimeIndex(pd.date_range("2024-01-02", periods=3, freq="B"), name="Date")
    return pd.DataFrame(
        {
            "Open": [185.0, 186.0, 187.0],
            "High": [186.0, 187.0, 188.0],
            "Low": [184.0, 185.0, 186.0],
            "Close": [185.5, 186.5, 187.5],
            "Adj Close": [185.5, 186.5, 187.5],
            "Volume": [1_000_000, 1_100_000, 1_200_000],
        },
        index=idx,
    )


def test_fetch_bars_normalizes_shape() -> None:
    src = YFinanceSource()
    with patch("yfinance.download", return_value=_mock_yf_df()):
        df = src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            end=datetime(2024, 1, 10, tzinfo=timezone.utc),
        )
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(df) == 3
    assert df["ts"].dt.tz is not None
    assert df["close"].iloc[0] == 185.5


def test_fetch_bars_empty_result() -> None:
    src = YFinanceSource()
    with patch("yfinance.download", return_value=pd.DataFrame()):
        df = src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            end=datetime(2024, 1, 10, tzinfo=timezone.utc),
        )
    assert df.empty
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_fetch_bars_rejects_unsupported_market() -> None:
    src = YFinanceSource()
    with pytest.raises(ValueError):
        src.fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"),
            start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            end=datetime(2024, 1, 2, tzinfo=timezone.utc),
        )


def test_fetch_bars_invalid_timeframe() -> None:
    src = YFinanceSource()
    with pytest.raises(ValueError):
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            end=datetime(2024, 1, 2, tzinfo=timezone.utc),
            timeframe="tick",
        )
