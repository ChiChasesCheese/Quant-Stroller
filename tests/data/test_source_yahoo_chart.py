"""Verify YahooChartSource parses the v8 chart JSON correctly. No network — patches requests.get."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pandas as pd
import pytest
import requests

from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource, yahoo_code

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 10, tzinfo=UTC)


def _payload(timestamp, o, h, low, c, v) -> dict:  # type: ignore[no-untyped-def]
    return {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL", "currency": "USD"},
                    "timestamp": timestamp,
                    "indicators": {
                        "quote": [{"open": o, "high": h, "low": low, "close": c, "volume": v}]
                    },
                }
            ],
            "error": None,
        }
    }


def _resp(payload: dict, status: int = 200) -> Mock:
    m = Mock()
    m.status_code = status
    m.json.return_value = payload
    m.raise_for_status.return_value = None
    return m


def _ts(*days: int) -> list[int]:
    return [int(datetime(2024, 1, d, tzinfo=UTC).timestamp()) for d in days]


def test_fetch_bars_normalizes_shape() -> None:
    payload = _payload(
        _ts(2, 3, 4),
        o=[185.0, 186.0, 187.0],
        h=[186.0, 187.0, 188.0],
        low=[184.0, 185.0, 186.0],
        c=[185.5, 186.5, 187.5],
        v=[1_000_000, 1_100_000, 1_200_000],
    )
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(df) == 3
    assert df["ts"].dt.tz is not None
    assert df["close"].iloc[0] == 185.5


def test_fetch_bars_drops_null_bars() -> None:
    payload = _payload(
        _ts(2, 3, 4, 5),
        o=[185.0, None, 187.0, 188.0],
        h=[186.0, None, 188.0, 189.0],
        low=[184.0, None, 186.0, 187.0],
        c=[185.5, None, 187.5, 188.5],
        v=[1_000_000, None, 1_200_000, 1_300_000],
    )
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert len(df) == 3  # the all-null halted bar is gone
    assert df["close"].tolist() == [185.5, 187.5, 188.5]


def test_fetch_bars_empty_result() -> None:
    payload = {"chart": {"result": None, "error": None}}
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert df.empty
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_falls_back_from_query1_to_query2() -> None:
    payload = _payload(_ts(2), o=[185.0], h=[186.0], low=[184.0], c=[185.5], v=[1_000_000])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get",
        side_effect=[requests.RequestException("query1 down"), _resp(payload)],
    ) as g:
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert g.call_count == 2
    assert len(df) == 1


def _adj_payload() -> dict:
    return {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": _ts(2, 3),
                    "indicators": {
                        "quote": [
                            {
                                "open": [100.0, 110.0],
                                "high": [101.0, 111.0],
                                "low": [99.0, 109.0],
                                "close": [100.0, 110.0],
                                "volume": [1000, 1100],
                            }
                        ],
                        "adjclose": [{"adjclose": [90.0, 110.0]}],  # ratio 0.9, then 1.0
                    },
                }
            ],
            "error": None,
        }
    }


def test_adjusted_scales_ohlc_by_adjclose() -> None:
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(_adj_payload())
    ):
        df = YahooChartSource(adjusted=True).fetch_bars(
            Symbol.parse("us.stock.AAPL"), start=_START, end=_END
        )
    assert df["close"].tolist() == [90.0, 110.0]  # close := adjclose
    assert df["open"].tolist() == [90.0, 110.0]  # open scaled by same daily ratio


def test_unadjusted_keeps_raw_close() -> None:
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(_adj_payload())
    ):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert df["close"].tolist() == [100.0, 110.0]  # raw close unchanged


def test_no_data_4xx_returns_empty() -> None:
    # Yahoo answers 4xx with a no-data error for a pre-listing range — that's empty,
    # not a failure (the head gap of a late-listing symbol legitimately hits this).
    payload = {
        "chart": {
            "result": None,
            "error": {"code": "Not Found", "description": "No data found, symbol may be delisted"},
        }
    }
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload, status=404)
    ):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert df.empty


def test_raises_when_all_hosts_fail() -> None:
    with (
        patch(
            "quant.data.sources.yahoo_chart_src.requests.get",
            side_effect=requests.RequestException("down"),
        ),
        pytest.raises(RuntimeError),
    ):
        YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)


def test_daily_ts_floored_to_session_date() -> None:
    # v8 stamps daily bars at the session open (14:30 UTC for US equities); the
    # source must floor them to midnight so they key like YFinanceSource in DuckDB.
    open_ts = int(datetime(2024, 1, 2, 14, 30, tzinfo=UTC).timestamp())
    payload = _payload([open_ts], o=[185.0], h=[186.0], low=[184.0], c=[185.5], v=[1_000_000])
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert df["ts"].iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")


def test_intraday_ts_not_floored() -> None:
    bar_ts = int(datetime(2024, 1, 2, 14, 30, tzinfo=UTC).timestamp())
    payload = _payload([bar_ts], o=[185.0], h=[186.0], low=[184.0], c=[185.5], v=[1_000_000])
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)):
        df = YahooChartSource().fetch_bars(
            Symbol.parse("us.stock.AAPL"), start=_START, end=_END, timeframe="1h"
        )
    assert df["ts"].iloc[0] == pd.Timestamp("2024-01-02 14:30", tz="UTC")


def test_supports_fx_spot() -> None:
    # FX is the same v8 chart endpoint; the source just has to accept the market.
    assert YahooChartSource().supports(Symbol.parse("fx.spot.EURUSD=X"))


def test_fetch_bars_fx_spot() -> None:
    # Yahoo returns FX bars natively for tickers like EURUSD=X (code is used
    # verbatim in the URL). Daily ts still floored to UTC midnight.
    payload = _payload(
        _ts(2, 3, 4),
        o=[1.10, 1.11, 1.12],
        h=[1.11, 1.12, 1.13],
        low=[1.09, 1.10, 1.11],
        c=[1.105, 1.115, 1.125],
        v=[0, 0, 0],
    )
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)):
        df = YahooChartSource().fetch_bars(Symbol.parse("fx.spot.EURUSD=X"), start=_START, end=_END)
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(df) == 3
    assert df["close"].iloc[0] == 1.105
    assert df["ts"].iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")


def test_supports_crypto_spot() -> None:
    # Same v8 endpoint again; Yahoo serves crypto natively (BTC-USD, ETH-USD, ...).
    assert YahooChartSource().supports(Symbol.parse("crypto.spot.BTC/USDT"))


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("crypto.spot.BTC/USDT", "BTC-USD"),  # stablecoin quote -> Yahoo's USD-quoted twin
        ("crypto.spot.ETH/USD", "ETH-USD"),
        ("crypto.spot.ETH/BTC", "ETH-BTC"),  # non-stable quote kept as-is
        ("crypto.spot.BTC-USD", "BTC-USD"),  # already a Yahoo ticker -> verbatim
        ("us.stock.AAPL", "AAPL"),
        ("fx.spot.EURUSD", "EURUSD=X"),  # canonical raw/EODHD code -> Yahoo's =X suffix
        ("fx.spot.EURUSD=X", "EURUSD=X"),  # already a Yahoo ticker -> verbatim
    ],
)
def test_yahoo_code_translation(symbol: str, expected: str) -> None:
    """Only a slash-quoted crypto pair is rewritten; every other market's code is already
    a Yahoo ticker at the call sites and must reach the URL untouched."""
    assert yahoo_code(Symbol.parse(symbol)) == expected


def test_fetch_bars_crypto_uses_the_translated_ticker() -> None:
    payload = _payload(
        _ts(2, 3, 4),
        o=[42000.0, 42500.0, 43000.0],
        h=[42600.0, 43100.0, 43600.0],
        low=[41500.0, 42000.0, 42500.0],
        c=[42400.0, 42900.0, 43400.0],
        v=[1e9, 1.1e9, 1.2e9],
    )
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_resp(payload)
    ) as get:
        df = YahooChartSource().fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"), start=_START, end=_END
        )
    assert "BTC-USD" in get.call_args.args[0]
    assert df["close"].iloc[0] == 42400.0


def test_fetch_bars_rejects_unsupported_market() -> None:
    with pytest.raises(ValueError):
        YahooChartSource().fetch_bars(Symbol.parse("cn.stock.000001"), start=_START, end=_END)


def test_fetch_bars_invalid_timeframe() -> None:
    with pytest.raises(ValueError):
        YahooChartSource().fetch_bars(
            Symbol.parse("us.stock.AAPL"), start=_START, end=_END, timeframe="tick"
        )
