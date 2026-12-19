"""EODHDIntradaySource parses /api/intraday into standard bars. No network.

qs-3jxz: EODHD's vendor `timestamp` is empirically OPEN-stamped (see the module docstring's
volume-spike-at-session-open probe) -- ``fetch_bars`` now shifts every ``ts`` by one bar width
so the fixtures below (raw vendor ts, e.g. ``13:30``) produce a close-time ``ts`` one bar width
later (``13:31`` for a 1m bar)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pandas as pd
import pytest
import requests

from quant.core.symbols import Symbol
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource, eodhd_code

_COLS = ["ts", "open", "high", "low", "close", "volume"]


def _bar(unix: int, c: float) -> dict:  # type: ignore[type-arg]
    return {
        "timestamp": unix,
        "gmtoffset": 0,
        "datetime": "x",
        "open": c,
        "high": c + 1,
        "low": c - 1,
        "close": c,
        "volume": 1000,
    }


def _resp(rows: list) -> Mock:  # type: ignore[type-arg]
    m = Mock()
    m.status_code = 200
    m.json.return_value = rows
    return m


def test_symbol_to_eodhd_code() -> None:
    assert eodhd_code(Symbol.parse("us.stock.AAPL")) == "AAPL.US"
    assert eodhd_code(Symbol.parse("crypto.spot.BTC/USDT")) == "BTC-USD.CC"
    assert eodhd_code(Symbol.parse("fx.spot.EURUSD")) == "EURUSD.FOREX"


def test_fetch_parses_intraday_shape() -> None:
    base = int(datetime(2024, 6, 25, 13, 30, tzinfo=UTC).timestamp())
    rows = [_bar(base, 100.0), _bar(base + 60, 101.0)]
    with patch("quant.data.sources.eodhd_intraday_src.requests.get", return_value=_resp(rows)):
        df = EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 6, 25, tzinfo=UTC),
            end=datetime(2024, 6, 26, tzinfo=UTC),
            timeframe="1m",
        )
    assert list(df.columns) == _COLS
    assert df["close"].tolist() == [100.0, 101.0]
    assert df["ts"].dt.tz is not None
    # qs-3jxz: vendor raw ts (bar OPEN) is 13:30; produced ts (bar CLOSE) is +1 bar width (1m).
    assert df["ts"].iloc[0] == pd.Timestamp("2024-06-25 13:31", tz="UTC")


def test_fetch_chunks_long_range_and_dedups() -> None:
    # A 20-day 1m request must be split into multiple windows (chunked) and merged.
    base = int(datetime(2024, 6, 1, 13, 30, tzinfo=UTC).timestamp())
    win1 = [_bar(base, 1.0), _bar(base + 60, 2.0)]
    win2 = [_bar(base + 60, 2.0), _bar(base + 120, 3.0)]  # overlaps win1 by one bar
    with patch(
        "quant.data.sources.eodhd_intraday_src.requests.get",
        side_effect=[_resp(win1), _resp(win2), _resp([]), _resp([])],
    ) as g:
        df = EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 6, 1, tzinfo=UTC),
            end=datetime(2024, 6, 21, tzinfo=UTC),
            timeframe="1m",
        )
    assert g.call_count >= 2  # chunked
    assert df["close"].tolist() == [1.0, 2.0, 3.0]  # overlap deduped


def test_unsupported_timeframe_raises() -> None:
    with pytest.raises(ValueError):
        EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 6, 1, tzinfo=UTC),
            end=datetime(2024, 6, 2, tzinfo=UTC),
            timeframe="1d",
        )


def test_unsupported_market_raises() -> None:
    with pytest.raises(ValueError):
        EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("foo.bar.BAZ"),
            start=datetime(2024, 6, 1, tzinfo=UTC),
            end=datetime(2024, 6, 2, tzinfo=UTC),
            timeframe="1m",
        )


def test_empty_key_no_network() -> None:
    with patch("quant.data.sources.eodhd_intraday_src.requests.get") as g:
        df = EODHDIntradaySource(api_key="").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 6, 1, tzinfo=UTC),
            end=datetime(2024, 6, 2, tzinfo=UTC),
            timeframe="1m",
        )
    assert df.empty
    assert list(df.columns) == _COLS
    g.assert_not_called()


def test_fetch_bars_rejects_naive_window() -> None:
    """intraday entry rejects naive (qs-eeg): the guard runs before the network and key checks; no
    network."""
    with pytest.raises(TypeError, match="tz-aware"):
        EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 6, 1),
            end=datetime(2024, 6, 2, tzinfo=UTC),
        )
    with pytest.raises(TypeError, match="tz-aware"):
        EODHDIntradaySource(api_key="").fetch_bars(  # empty key does not let naive through
            Symbol.parse("us.stock.AAPL"),
            start=datetime(2024, 6, 1, tzinfo=UTC),
            end=datetime(2024, 6, 2),
        )


def test_a_transport_failure_is_logged_without_the_key() -> None:
    """This module and the macro EOD source are the only two places in the repo that write a
    vendor exception into a log sink — and the exception message carries the request URL,
    which carries ``api_token=<key>``. Unlike the 401 that opened qs-wm55, a transport
    failure fires while the key is still LIVE, so the sink would archive a working
    credential."""
    from loguru import logger
    from urllib3.exceptions import MaxRetryError

    key = "live-key-do-not-publish"
    boom = requests.ConnectionError(
        MaxRetryError(
            "HTTPSConnectionPool(host='eodhd.com', port=443)",
            f"/api/intraday/AAPL.US?api_token={key}&interval=1m",
            "connection refused",
        )
    )
    written: list[str] = []
    handler = logger.add(written.append, format="{message}")
    try:
        with patch("quant.data.sources.eodhd_intraday_src.requests.get", side_effect=boom):
            df = EODHDIntradaySource(api_key=key).fetch_bars(
                Symbol.parse("us.stock.AAPL"),
                start=datetime(2024, 6, 1, tzinfo=UTC),
                end=datetime(2024, 6, 2, tzinfo=UTC),
                timeframe="1m",
            )
    finally:
        logger.remove(handler)

    assert df.empty  # unreachable vendor is still a soft failure here, as before
    logged = "\n".join(written)
    assert "unreachable" in logged, "the warning must still be emitted, just scrubbed"
    assert key not in logged, logged
    assert "api_token=***" in logged
