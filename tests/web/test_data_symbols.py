"""Spec for the symbol search endpoint."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_symbols_filters_case_insensitively() -> None:
    resp = _client().get("/api/data/symbols", params={"dataset": "bars", "q": "aapl"})

    assert resp.status_code == 200
    symbols = [s["symbol"] for s in resp.json()["symbols"]]
    assert "us.stock.AAPL" in symbols
    assert all("aapl" in s.lower() for s in symbols)


def test_symbols_carry_coverage_dates() -> None:
    resp = _client().get("/api/data/symbols", params={"dataset": "bars", "q": "us.stock.AAPL"})

    entry = resp.json()["symbols"][0]
    # the synthetic baseline spans 2018-01-02 -> 2021-06-30 (tests/conftest.py)
    assert entry["start"] and entry["start"].startswith("2018-01")
    assert entry["end"] and entry["end"] > entry["start"]


def test_symbols_respects_limit() -> None:
    resp = _client().get("/api/data/symbols", params={"dataset": "bars", "limit": 3})
    assert len(resp.json()["symbols"]) == 3


def test_unknown_dataset_is_404() -> None:
    assert _client().get("/api/data/symbols", params={"dataset": "nope"}).status_code == 404


def test_unavailable_dataset_is_503(monkeypatch) -> None:
    # hermetic: force the raw-root probe to "absent" (host-independent; CI may run on fornax)
    from quant.web import datasets

    monkeypatch.setattr(datasets, "_raw_has", lambda exchange: False)
    resp = _client().get("/api/data/symbols", params={"dataset": "panel.us_stock"})
    assert resp.status_code == 503
