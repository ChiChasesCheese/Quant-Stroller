"""Spec for the ensemble+optimizer report endpoint — offline via TestClient.

Slow (~10-30s): ``ensemble_lab`` runs a real min-variance blend + constrained optimizer
over the committed baseline; not mocked (see CLAUDE.md — tests are the adapter spec, and
this is the one adapter under test).
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_ensemble_endpoint_returns_schema_valid_payload() -> None:
    resp = _client().get("/api/reports/ensemble", params={"lookback": 252, "window": 252})

    assert resp.status_code == 200
    body = resp.json()

    assert "combo" in body["equity"]["series"]
    assert len(body["equity"]["index"]) == len(body["equity"]["series"]["combo"])

    assert len(body["blend_weights"]["series"]) > 0
    assert len(body["blend_weights"]["index"]) > 0

    labels = body["target_top"]["labels"]
    values = body["target_top"]["values"]
    assert len(labels) == len(values)
    assert len(labels) <= 15

    assert body["gross"] >= abs(body["sum_w"])
