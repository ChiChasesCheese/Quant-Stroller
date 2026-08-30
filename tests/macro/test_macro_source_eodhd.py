"""EODHDMacroSource parses the EOD endpoint into long-format macro records. No network."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pandas as pd

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.sources.eodhd_src import EODHDMacroSource

_START = datetime(2024, 6, 1, tzinfo=UTC)
_END = datetime(2024, 6, 10, tzinfo=UTC)


def _eod(rows: list[dict]) -> Mock:  # type: ignore[type-arg]
    m = Mock()
    m.status_code = 200
    m.json.return_value = rows
    return m


def _forbidden() -> Mock:
    m = Mock()
    m.status_code = 403
    m.text = "Forbidden"
    m.json.side_effect = ValueError("not json")
    return m


_UST10Y_ROWS = [
    {
        "date": "2024-06-03",
        "open": 4.5,
        "high": 4.5,
        "low": 4.38,
        "close": 4.395,
        "adjusted_close": 4.395,
        "volume": 0,
    },
    {
        "date": "2024-06-04",
        "open": 4.395,
        "high": 4.41,
        "low": 4.31,
        "close": 4.331,
        "adjusted_close": 4.331,
        "volume": 0,
    },
]

_HYG_ROWS = [
    {
        "date": "2024-06-03",
        "open": 76.7,
        "high": 76.9,
        "low": 76.7,
        "close": 76.89,
        "adjusted_close": 68.36,
        "volume": 32498777,
    },
]


def test_fetch_rate_uses_close() -> None:
    with patch("quant.data.macro.sources.eodhd_src.requests.get", return_value=_eod(_UST10Y_ROWS)):
        df = EODHDMacroSource(api_key="tok").fetch(["UST10Y"], _START, _END)
    assert list(df.columns) == MACRO_COLS
    assert df["series_id"].unique().tolist() == ["UST10Y"]
    assert df["value"].tolist() == [4.395, 4.331]
    assert df["date"].dt.tz is not None
    assert df["date"].iloc[0] == pd.Timestamp("2024-06-03", tz="UTC")


def test_fetch_price_uses_adjusted_close() -> None:
    with patch("quant.data.macro.sources.eodhd_src.requests.get", return_value=_eod(_HYG_ROWS)):
        df = EODHDMacroSource(api_key="tok").fetch(["HYG"], _START, _END)
    assert df["value"].tolist() == [68.36]  # total-return (adjusted) close, not 76.89


def test_multiple_series_concatenated() -> None:
    with patch(
        "quant.data.macro.sources.eodhd_src.requests.get",
        side_effect=[_eod(_UST10Y_ROWS), _eod(_HYG_ROWS)],
    ):
        df = EODHDMacroSource(api_key="tok").fetch(["UST10Y", "HYG"], _START, _END)
    assert set(df["series_id"]) == {"UST10Y", "HYG"}
    assert len(df) == 3


def test_forbidden_series_skipped() -> None:
    # macro-indicator-tier symbols 403; the series is skipped so a fallback can fill it.
    with patch("quant.data.macro.sources.eodhd_src.requests.get", return_value=_forbidden()):
        df = EODHDMacroSource(api_key="tok").fetch(["UST10Y"], _START, _END)
    assert df.empty
    assert list(df.columns) == MACRO_COLS


def test_empty_list_skipped() -> None:
    with patch("quant.data.macro.sources.eodhd_src.requests.get", return_value=_eod([])):
        df = EODHDMacroSource(api_key="tok").fetch(["UST10Y"], _START, _END)
    assert df.empty


def test_unknown_series_skipped() -> None:
    with patch("quant.data.macro.sources.eodhd_src.requests.get", return_value=_eod(_UST10Y_ROWS)):
        df = EODHDMacroSource(api_key="tok").fetch(["NOPE", "UST10Y"], _START, _END)
    assert df["series_id"].unique().tolist() == ["UST10Y"]


def test_no_api_key_returns_empty_without_network() -> None:
    with patch("quant.data.macro.sources.eodhd_src.requests.get") as g:
        df = EODHDMacroSource(api_key="").fetch(["UST10Y"], _START, _END)
    assert df.empty
    g.assert_not_called()


def test_a_transport_failure_is_logged_without_the_key() -> None:
    """The sibling of the intraday source's test: these two are the only places in the repo
    that write a vendor exception into a log sink, and the message carries
    ``api_token=<key>`` (qs-wm55). A transport failure fires with a LIVE key."""
    import requests
    from loguru import logger
    from urllib3.exceptions import MaxRetryError

    key = "live-key-do-not-publish"
    boom = requests.ConnectionError(
        MaxRetryError(
            "HTTPSConnectionPool(host='eodhd.com', port=443)",
            f"/api/eod/DGS10.GBOND?api_token={key}&fmt=json",
            "connection refused",
        )
    )
    written: list[str] = []
    handler = logger.add(written.append, format="{message}")
    try:
        with patch("quant.data.macro.sources.eodhd_src.requests.get", side_effect=boom):
            df = EODHDMacroSource(api_key=key).fetch(["UST10Y"], _START, _END)
    finally:
        logger.remove(handler)

    assert df.empty
    logged = "\n".join(written)
    assert "unreachable" in logged, "the warning must still be emitted, just scrubbed"
    assert key not in logged, logged
    assert "api_token=***" in logged
