"""Spec for the macro report endpoint — offline via TestClient, committed CSV baseline."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_macro_endpoint_returns_available_and_panel() -> None:
    resp = _client().get("/api/reports/macro", params={"series": "VIX,UST10Y,UST3M"})

    assert resp.status_code == 200
    body = resp.json()
    assert "VIX" in body["available"]
    requested = {"VIX", "UST10Y", "UST3M"}
    assert requested & set(body["panel"]["series"]) <= requested
    assert set(body["panel"]["series"]).issubset(requested)
    assert len(body["panel"]["series"]) > 0


def test_macro_endpoint_computes_term_spread_when_both_legs_selected() -> None:
    resp = _client().get("/api/reports/macro", params={"series": "UST10Y,UST3M"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["term_spread"] is not None
    assert set(body["term_spread"]["series"]) == {"term_spread"}
    assert len(body["term_spread"]["index"]) == len(body["term_spread"]["series"]["term_spread"])


def test_macro_endpoint_omits_term_spread_when_only_one_leg_selected() -> None:
    resp = _client().get("/api/reports/macro", params={"series": "VIX"})

    assert resp.status_code == 200
    assert resp.json()["term_spread"] is None


def test_macro_endpoint_empty_selection_is_safe_200() -> None:
    resp = _client().get("/api/reports/macro", params={"series": ""})

    assert resp.status_code == 200
    body = resp.json()
    assert body["panel"] == {"index": [], "series": {}}
    assert body["term_spread"] is None


def test_macro_endpoint_unknown_series_is_safe_200() -> None:
    resp = _client().get("/api/reports/macro", params={"series": "NOPE_SUCH_SERIES"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["panel"] == {"index": [], "series": {}}
