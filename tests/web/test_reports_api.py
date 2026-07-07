"""Spec for the factor-lab report endpoint — offline via TestClient."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_factor_lab_endpoint_returns_schema_valid_payload() -> None:
    resp = _client().get("/api/reports/factor-lab", params={"fit": "ols", "lookback": 252})

    assert resp.status_code == 200
    body = resp.json()
    assert body["n_names"] > 0
    assert len(body["factor_names"]) == len(body["factor_cov"]["labels"])
    assert set(body["attribution_cum"]["series"]) == {"total", "factor", "specific"}
    assert len(body["attribution_cum"]["index"]) == len(body["attribution_cum"]["series"]["total"])
    assert isinstance(body["decay_gate"], str)


def test_factor_lab_rejects_bad_fit() -> None:
    resp = _client().get("/api/reports/factor-lab", params={"fit": "banana"})
    assert resp.status_code == 422  # Literal validation
