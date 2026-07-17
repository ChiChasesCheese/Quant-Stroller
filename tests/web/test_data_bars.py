"""Spec for the single-symbol bars endpoints (Arrow + JSON flavors)."""

from __future__ import annotations

import pyarrow as pa
from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_bars_arrow_stream_has_ohlcv_schema() -> None:
    resp = _client().get(
        "/api/data/bars",
        params={"symbol": "us.stock.AAPL", "start": "2020-01-01", "end": "2020-03-01"},
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/vnd.apache.arrow.stream")
    table = pa.ipc.open_stream(resp.content).read_all()
    assert table.column_names == ["date", "open", "high", "low", "close", "volume"]
    assert 30 <= table.num_rows <= 45  # ~2 months of US sessions


def test_bars_arrow_is_out_of_the_openapi_schema() -> None:
    assert "/api/data/bars" not in create_app().openapi()["paths"]


def test_bars_json_matches_lightweight_charts_shape() -> None:
    resp = _client().get(
        "/api/data/bars/json",
        params={"symbol": "us.stock.AAPL", "start": "2020-01-01", "end": "2020-02-01"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "us.stock.AAPL"
    first = body["bars"][0]
    assert set(first) == {"time", "open", "high", "low", "close", "volume"}
    assert first["time"].startswith("2020-01")
    times = [b["time"] for b in body["bars"]]
    assert times == sorted(times)


def test_bars_unknown_symbol_is_404() -> None:
    resp = _client().get("/api/data/bars/json", params={"symbol": "us.stock.NOPE_XYZ"})
    assert resp.status_code == 404


def test_bars_invalid_symbol_is_422() -> None:
    resp = _client().get("/api/data/bars/json", params={"symbol": "not-a-symbol"})
    assert resp.status_code == 422
    assert "Invalid symbol" in resp.json()["detail"]


def test_bars_bad_date_is_422() -> None:
    resp = _client().get(
        "/api/data/bars/json",
        params={"symbol": "us.stock.AAPL", "start": "not-a-date"},
    )
    assert resp.status_code == 422
    assert "bad date" in resp.json()["detail"]
