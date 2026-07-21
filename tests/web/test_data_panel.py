"""Spec for the bounded panel/macro slice endpoints."""

from __future__ import annotations

import pyarrow as pa
from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_panel_requires_a_date_window() -> None:
    resp = _client().get("/api/data/panel", params={"market": "us.stock"})
    assert resp.status_code == 422


def test_panel_rejects_too_many_codes() -> None:
    codes = ",".join(f"C{i}" for i in range(101))
    resp = _client().get(
        "/api/data/panel",
        params={"market": "us.stock", "start": "2020-01-01", "end": "2020-06-01", "codes": codes},
    )
    assert resp.status_code == 422
    assert "100" in resp.json()["detail"]


def test_panel_rejects_oversized_window() -> None:
    resp = _client().get(
        "/api/data/panel",
        params={"market": "us.stock", "start": "2010-01-01", "end": "2020-01-01", "codes": "AAPL"},
    )
    assert resp.status_code == 422
    assert "1830" in resp.json()["detail"]


def test_panel_unavailable_dataset_is_503(monkeypatch) -> None:
    # hermetic: force the raw-root probe to "absent" (host-independent; CI may run
    # on fornax) — the endpoint must refuse, matching the catalog.
    from quant.web import datasets

    monkeypatch.setattr(datasets, "_raw_has", lambda exchange: False)
    resp = _client().get(
        "/api/data/panel",
        params={"market": "us.stock", "start": "2020-01-01", "end": "2020-06-01", "codes": "AAPL"},
    )
    assert resp.status_code == 503


def test_panel_unknown_market_is_404() -> None:
    resp = _client().get(
        "/api/data/panel",
        params={"market": "mars.rock", "start": "2020-01-01", "end": "2020-06-01"},
    )
    assert resp.status_code == 404


def test_macro_returns_long_table_from_committed_csv() -> None:
    resp = _client().get(
        "/api/data/macro",
        params={"series": "VIX,UST10Y", "start": "2020-01-01", "end": "2020-12-31"},
    )

    assert resp.status_code == 200
    table = pa.ipc.open_stream(resp.content).read_all()
    assert table.column_names == ["date", "series_id", "value"]
    assert str(table.schema.field("date").type) == "date32[day]"
    series = set(table.column("series_id").to_pylist())
    assert series == {"VIX", "UST10Y"}
    assert table.num_rows > 300  # two daily series over a year
