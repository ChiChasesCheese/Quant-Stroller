"""CBOEIndexSource: parses both CSV shapes, skips unknown, clips. Network mocked."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.sources import cboe_src
from quant.data.macro.sources.cboe_src import CBOEIndexSource

_OHLC = (
    "DATE,OPEN,HIGH,LOW,CLOSE\n01/02/2020,19.0,19.5,18.5,19.20\n01/03/2020,19.2,19.9,19.1,19.80\n"
)
_VVIX = "DATE,VVIX\n01/02/2020,110.5\n01/03/2020,112.0\n"


class _Resp:
    status_code = 200

    def __init__(self, text: str) -> None:
        self.text = text


def _patch(monkeypatch, mapping: dict[str, str]) -> None:  # type: ignore[no-untyped-def]
    def _get(url: str, **kwargs: Any) -> _Resp:
        stem = url.split("/")[-1].replace("_History.csv", "")
        return _Resp(mapping[stem])

    monkeypatch.setattr(cboe_src.requests, "get", _get)


def test_parses_ohlc_takes_close(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _patch(monkeypatch, {"VIX3M": _OHLC})
    df = CBOEIndexSource().fetch(
        ["VIX3M"], datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 12, 31, tzinfo=UTC)
    )
    assert list(df.columns) == MACRO_COLS
    assert df["value"].tolist() == [19.20, 19.80]  # CLOSE column
    assert df["date"].dt.tz is not None
    assert (df["series_id"] == "VIX3M").all()


def test_parses_two_column_vvix(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _patch(monkeypatch, {"VVIX": _VVIX})
    df = CBOEIndexSource().fetch(
        ["VVIX"], datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 12, 31, tzinfo=UTC)
    )
    assert df["value"].tolist() == [110.5, 112.0]  # second column


def test_clips_to_window(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _patch(monkeypatch, {"VIX3M": _OHLC})
    df = CBOEIndexSource().fetch(
        ["VIX3M"], datetime(2020, 1, 3, tzinfo=UTC), datetime(2020, 1, 3, tzinfo=UTC)
    )
    assert df["date"].dt.date.astype(str).tolist() == ["2020-01-03"]


def test_unknown_series_skipped_without_network(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def _boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("no network for a non-CBOE series")

    monkeypatch.setattr(cboe_src.requests, "get", _boom)
    # SPX has no `cboe` stem in the catalog -> skipped, empty, no request.
    df = CBOEIndexSource().fetch(
        ["SPX"], datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 2, 1, tzinfo=UTC)
    )
    assert df.empty
    assert list(df.columns) == MACRO_COLS


def test_http_error_degrades_to_empty(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class _Bad:
        status_code = 500
        text = ""

    monkeypatch.setattr(cboe_src.requests, "get", lambda *a, **k: _Bad())
    df = CBOEIndexSource().fetch(
        ["VVIX"], datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 2, 1, tzinfo=UTC)
    )
    assert df.empty
