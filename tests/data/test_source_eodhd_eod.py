"""EODHDEODSource parses /api/eod into standard bars. No network — the payload
fixtures under tests/fixtures/eodhd/ are real recorded responses (2026-07-06),
so the parse contract is pinned against what the vendor actually sends."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd
import pytest
import requests

from quant.core.symbols import Symbol
from quant.data.sources.eodhd_eod_src import EODHDEODSource

_COLS = ["ts", "open", "high", "low", "close", "volume"]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "eodhd"


def _resp(rows: list) -> Mock:  # type: ignore[type-arg]
    m = Mock()
    m.status_code = 200
    m.json.return_value = rows
    return m


def _recorded(code: str) -> list:  # type: ignore[type-arg]
    return json.loads((FIXTURES / f"{code}.json").read_text())


def _fetch(code: str = "SPY", **kwargs: object) -> pd.DataFrame:
    with patch(
        "quant.data.sources.eodhd_eod_src.requests.get",
        return_value=_resp(_recorded(f"{code}.US")),
    ):
        return EODHDEODSource(api_key="tok", **kwargs).fetch_bars(  # type: ignore[arg-type]
            Symbol.parse(f"us.stock.{code}"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2025, 12, 31, tzinfo=UTC),
        )


def test_parses_recorded_payload_to_bars_contract() -> None:
    df = _fetch("SPY")
    assert list(df.columns) == _COLS
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing
    assert df["ts"].iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")  # floored to midnight
    assert len(df) == 502
    assert df["volume"].dtype == "float64"


def test_close_is_vendor_close_by_default_adjusted_optin() -> None:
    raw = _recorded("SPY.US")
    assert _fetch("SPY")["close"].iloc[0] == raw[0]["close"]
    assert _fetch("SPY", adjusted=True)["close"].iloc[0] == raw[0]["adjusted_close"]


def test_adjusted_rescales_ohl_onto_the_close_basis() -> None:
    """One bar, one price basis. The vendor only adjusts ``close``; leaving open/high/low
    raw would put a bar on two bases, and ``open / close.shift(1)`` would then manufacture
    phantom overnight returns of tens of percent per day."""
    raw = _recorded("SPY.US")
    verbatim, adj = _fetch("SPY"), _fetch("SPY", adjusted=True)
    scale = raw[0]["adjusted_close"] / raw[0]["close"]
    assert scale < 0.999, "fixture must contain a real adjustment to make this test bite"
    for col in ("open", "high", "low"):
        assert adj[col].iloc[0] == pytest.approx(raw[0][col] * scale)
        assert adj[col].iloc[0] != pytest.approx(verbatim[col].iloc[0])
    # intraday shape is basis-invariant: rescaling cancels within a bar
    assert (adj["close"] / adj["open"]).iloc[0] == pytest.approx(
        (verbatim["close"] / verbatim["open"]).iloc[0]
    )


def test_unsupported_market_rejected() -> None:
    with pytest.raises(ValueError, match=r"cn\.stock"):
        EODHDEODSource(api_key="tok").fetch_bars(
            Symbol.parse("cn.stock.000001"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
        )


def test_non_daily_timeframe_rejected() -> None:
    with pytest.raises(ValueError, match="1d"):
        EODHDEODSource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.SPY"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
            timeframe="1m",
        )


class TestTheKeyNeverLeavesInAnErrorMessage:
    """The URL this adapter builds carries ``api_token=<key>``, and every requests failure
    mode puts that URL in its message (qs-wm55). Tested here, at the adapter, and not only
    through ``quant.data.provision``: provision redacts again on its own seam, so a
    provision-level test stays green even if this adapter's redaction is deleted."""

    _KEY = "live-key-do-not-publish"

    def _fetch(self, boom: Exception | Mock) -> None:
        side: dict[str, object] = (
            {"side_effect": boom} if isinstance(boom, Exception) else {"return_value": boom}
        )
        with patch("quant.data.sources.eodhd_eod_src.requests.get", **side):  # type: ignore[arg-type]
            EODHDEODSource(api_key=self._KEY).fetch_bars(
                Symbol.parse("us.stock.SPY"),
                start=datetime(2024, 1, 1, tzinfo=UTC),
                end=datetime(2024, 2, 1, tzinfo=UTC),
            )

    def test_an_http_error_is_redacted(self) -> None:
        resp = requests.Response()
        resp.status_code = 401
        resp.reason = "Unauthorized"
        resp.url = f"https://eodhd.com/api/eod/SPY.US?api_token={self._KEY}&fmt=json"

        with pytest.raises(requests.HTTPError) as excinfo:
            self._fetch(resp)

        assert self._KEY not in str(excinfo.value)
        assert "api_token=***" in str(excinfo.value)

    def test_a_transport_error_is_redacted(self) -> None:
        """The dangerous one: it fires while the key is still LIVE, and it hides the URL
        inside an exception *object* in ``args`` — invisible to a string-only filter."""
        from urllib3.exceptions import MaxRetryError

        boom = requests.ConnectionError(
            MaxRetryError(
                "HTTPSConnectionPool(host='eodhd.com', port=443)",
                f"/api/eod/SPY.US?api_token={self._KEY}&fmt=json",
                "connection refused",
            )
        )

        with pytest.raises(requests.ConnectionError) as excinfo:
            self._fetch(boom)

        assert self._KEY not in str(excinfo.value), str(excinfo.value)
        assert "api_token=***" in str(excinfo.value)


def test_empty_key_short_circuits_without_network() -> None:
    with patch("quant.data.sources.eodhd_eod_src.requests.get") as get:
        df = EODHDEODSource(api_key="").fetch_bars(
            Symbol.parse("us.stock.SPY"),
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 2, 1, tzinfo=UTC),
        )
    assert df.empty and list(df.columns) == _COLS
    get.assert_not_called()
