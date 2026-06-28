"""EODHDIndicatorSource — the paved-but-dormant GDP/unemployment/calendar seam.

Today these endpoints 403 on our plan. The source must raise a clear
MacroAccessError *naming the endpoint* so the failure is self-explanatory, yet
parse correctly the moment the plan is upgraded (the 200 branch). No network."""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from quant.data.macro.base import MacroAccessError
from quant.data.macro.sources.eodhd_indicator_src import EODHDIndicatorSource


def _resp(status: int, payload: object) -> Mock:
    m = Mock()
    m.status_code = status
    m.text = payload if isinstance(payload, str) else ""
    if isinstance(payload, str):
        m.json.side_effect = ValueError("not json")
    else:
        m.json.return_value = payload
    return m


def test_gdp_forbidden_raises_naming_endpoint() -> None:
    with (
        patch(
            "quant.data.macro.sources.eodhd_indicator_src.requests.get",
            return_value=_resp(403, "Forbidden"),
        ),
        pytest.raises(MacroAccessError) as ei,
    ):
        EODHDIndicatorSource(api_key="tok").gdp("USA")
    assert "macro-indicator" in str(ei.value)


def test_economic_events_forbidden_raises_naming_endpoint() -> None:
    with (
        patch(
            "quant.data.macro.sources.eodhd_indicator_src.requests.get",
            return_value=_resp(403, "Forbidden"),
        ),
        pytest.raises(MacroAccessError) as ei,
    ):
        EODHDIndicatorSource(api_key="tok").economic_events()
    assert "economic-events" in str(ei.value)


def test_gdp_parses_when_entitled() -> None:
    payload = [
        {"CountryCode": "USA", "Indicator": "GDP", "Date": "2023-01-01", "Value": 26000.0},
        {"CountryCode": "USA", "Indicator": "GDP", "Date": "2024-01-01", "Value": 27000.0},
    ]
    with patch(
        "quant.data.macro.sources.eodhd_indicator_src.requests.get",
        return_value=_resp(200, payload),
    ):
        df = EODHDIndicatorSource(api_key="tok").gdp("USA")
    assert list(df.columns) == ["date", "value"]
    assert df["value"].tolist() == [26000.0, 27000.0]
    assert df["date"].dt.tz is not None


def test_no_key_raises() -> None:
    with pytest.raises(MacroAccessError):
        EODHDIndicatorSource(api_key="").gdp("USA")
