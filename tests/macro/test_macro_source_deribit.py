"""DeribitVolSource: parse DVOL candles, skip unknown, chunk+dedup. Network mocked."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.sources import deribit_src
from quant.data.macro.sources.deribit_src import DeribitVolSource

_DAY_MS = 86_400_000
_D0 = 1_614_000_000_000  # 2021-02-22-ish


def _candles(n: int, base_ms: int, close0: float) -> list[list[float]]:
    return [[base_ms + i * _DAY_MS, 40.0, 41.0, 39.0, close0 + i] for i in range(n)]


class _Resp:
    status_code = 200

    def __init__(self, data: list[list[float]]) -> None:
        self._data = data

    def json(self) -> dict[str, Any]:
        return {"result": {"data": self._data}}


def test_parses_close_and_contract(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(deribit_src.requests, "get", lambda *a, **k: _Resp(_candles(3, _D0, 50.0)))
    df = DeribitVolSource().fetch(
        ["DVOL_BTC"], datetime(2021, 2, 22, tzinfo=UTC), datetime(2021, 3, 1, tzinfo=UTC)
    )
    assert list(df.columns) == MACRO_COLS
    assert df["value"].tolist() == [50.0, 51.0, 52.0]  # close column
    assert df["date"].dt.tz is not None
    assert (df["series_id"] == "DVOL_BTC").all()


def test_unknown_series_skipped_without_network(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def _boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("no network for a non-Deribit series")

    monkeypatch.setattr(deribit_src.requests, "get", _boom)
    df = DeribitVolSource().fetch(
        ["VIX"], datetime(2021, 1, 1, tzinfo=UTC), datetime(2021, 2, 1, tzinfo=UTC)
    )
    assert df.empty
    assert list(df.columns) == MACRO_COLS


def test_chunks_long_window_and_dedups(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = {"n": 0}

    def _get(*a: Any, **k: Any) -> _Resp:
        calls["n"] += 1
        # Each call returns an overlapping candle at _D0 to exercise dedup.
        return _Resp(_candles(2, _D0, 30.0))

    monkeypatch.setattr(deribit_src.requests, "get", _get)
    # ~4 years > 900-day chunk -> multiple requests.
    df = DeribitVolSource().fetch(
        ["DVOL_BTC"], datetime(2021, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)
    )
    assert calls["n"] >= 2  # chunked
    assert df["date"].is_unique  # overlap deduped


def test_network_failure_degrades_to_empty(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class _Bad:
        status_code = 500

        def json(self) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(deribit_src.requests, "get", lambda *a, **k: _Bad())
    df = DeribitVolSource().fetch(
        ["DVOL_BTC"], datetime(2021, 1, 1, tzinfo=UTC), datetime(2021, 2, 1, tzinfo=UTC)
    )
    assert df.empty
