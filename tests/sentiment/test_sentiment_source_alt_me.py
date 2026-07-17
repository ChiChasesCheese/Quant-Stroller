"""AlternativeMeCryptoFngSource: parsing / clipping / contract. Network mocked."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from quant.data.sentiment.base import SENTIMENT_COLS
from quant.data.sentiment.sources import alt_me_fng_src
from quant.data.sentiment.sources.alt_me_fng_src import AlternativeMeCryptoFngSource

# alt.me returns newest-first, values + unix timestamps as strings.
_FAKE = {
    "name": "Fear and Greed Index",
    "data": [
        {"value": "30", "value_classification": "Fear", "timestamp": "1704153600"},  # 2024-01-02
        {"value": "20", "value_classification": "Extreme Fear", "timestamp": "1704067200"},  # 01-01
        {"value": "40", "value_classification": "Fear", "timestamp": "1703980800"},  # 2023-12-31
    ],
    "metadata": {"error": None},
}


class _FakeResp:
    status_code = 200

    def json(self) -> dict[str, Any]:
        return _FAKE


def _patch(monkeypatch, resp: Any) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(alt_me_fng_src.requests, "get", lambda *a, **k: resp)


def test_parses_to_contract(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _patch(monkeypatch, _FakeResp())
    df = AlternativeMeCryptoFngSource().fetch(
        ["CRYPTO_FNG"], datetime(2023, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)
    )
    assert list(df.columns) == SENTIMENT_COLS
    assert df["date"].is_monotonic_increasing  # sorted ascending despite newest-first input
    assert df["date"].dt.tz is not None
    assert df["value"].tolist() == [40.0, 20.0, 30.0]
    assert (df["series_id"] == "CRYPTO_FNG").all()


def test_clips_to_window(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _patch(monkeypatch, _FakeResp())
    df = AlternativeMeCryptoFngSource().fetch(
        ["CRYPTO_FNG"], datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC)
    )
    assert df["date"].dt.date.astype(str).tolist() == ["2024-01-01", "2024-01-02"]


def test_unserved_series_skipped_without_network(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called = {"n": 0}

    def _boom(*a: Any, **k: Any) -> Any:
        called["n"] += 1
        raise AssertionError("should not hit the network for an unserved id")

    monkeypatch.setattr(alt_me_fng_src.requests, "get", _boom)
    df = AlternativeMeCryptoFngSource().fetch(
        ["AAII_BULL_BEAR"], datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 2, 1, tzinfo=UTC)
    )
    assert df.empty
    assert list(df.columns) == SENTIMENT_COLS
    assert called["n"] == 0


def test_network_failure_degrades_to_empty(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class _Bad:
        status_code = 503

        def json(self) -> dict[str, Any]:
            return {}

    _patch(monkeypatch, _Bad())
    df = AlternativeMeCryptoFngSource().fetch(
        ["CRYPTO_FNG"], datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 2, 1, tzinfo=UTC)
    )
    assert df.empty
    assert list(df.columns) == SENTIMENT_COLS
