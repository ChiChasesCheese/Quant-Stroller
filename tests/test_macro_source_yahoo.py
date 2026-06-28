"""YahooMacroSource: free fallback via the v8 chart, with per-series scaling. No network."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.sources.yahoo_src import YahooMacroSource

_START = datetime(2024, 6, 1, tzinfo=UTC)
_END = datetime(2024, 6, 10, tzinfo=UTC)


def _ts(*days: int) -> list[int]:
    return [int(datetime(2024, 6, d, tzinfo=UTC).timestamp()) for d in days]


def _chart(timestamp: list[int], close: list, adjclose: list | None = None) -> Mock:  # type: ignore[type-arg]
    quote = {"close": close}
    indicators: dict = {"quote": [quote]}
    if adjclose is not None:
        indicators["adjclose"] = [{"adjclose": adjclose}]
    m = Mock()
    m.status_code = 200
    m.json.return_value = {
        "chart": {"result": [{"timestamp": timestamp, "indicators": indicators}], "error": None}
    }
    return m


def test_rate_scaled_to_percent() -> None:
    # ^TNX prints 43.95 for a 4.395% 10y yield; yahoo_scale=0.1 normalizes it.
    with patch(
        "quant.data.macro.sources.yahoo_src.requests.get",
        return_value=_chart(_ts(3, 4), close=[43.95, 43.31]),
    ):
        df = YahooMacroSource().fetch(["UST10Y"], _START, _END)
    assert list(df.columns) == MACRO_COLS
    assert df["value"].tolist() == pytest.approx([4.395, 4.331])
    assert df["date"].iloc[0] == pd.Timestamp("2024-06-03", tz="UTC")


def test_index_not_scaled() -> None:
    with patch(
        "quant.data.macro.sources.yahoo_src.requests.get",
        return_value=_chart(_ts(3), close=[13.11]),
    ):
        df = YahooMacroSource().fetch(["VIX"], _START, _END)
    assert df["value"].tolist() == [13.11]


def test_price_uses_adjclose() -> None:
    with patch(
        "quant.data.macro.sources.yahoo_src.requests.get",
        return_value=_chart(_ts(3), close=[76.89], adjclose=[68.36]),
    ):
        df = YahooMacroSource().fetch(["HYG"], _START, _END)
    assert df["value"].tolist() == [68.36]


def test_series_without_yahoo_symbol_skipped() -> None:
    # UST2Y has no Yahoo symbol in the catalog -> skipped, no network call.
    with patch("quant.data.macro.sources.yahoo_src.requests.get") as g:
        df = YahooMacroSource().fetch(["UST2Y"], _START, _END)
    assert df.empty
    g.assert_not_called()


def test_empty_result_skipped() -> None:
    m = Mock()
    m.status_code = 200
    m.json.return_value = {"chart": {"result": None, "error": None}}
    with patch("quant.data.macro.sources.yahoo_src.requests.get", return_value=m):
        df = YahooMacroSource().fetch(["VIX"], _START, _END)
    assert df.empty
    assert list(df.columns) == MACRO_COLS
