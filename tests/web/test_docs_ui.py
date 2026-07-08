"""Spec for the Scalar API-docs UI route — the single canonical docs surface."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def test_scalar_docs_serves_html_referencing_openapi() -> None:
    resp = TestClient(create_app()).get("/api/docs")

    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text.lower()
    assert "scalar" in body
    assert "/openapi.json" in body


def test_scalar_route_stays_out_of_the_openapi_schema() -> None:
    assert "/api/docs" not in create_app().openapi()["paths"]


def test_default_swagger_ui_is_disabled() -> None:
    # Check the route table, not GET /docs: with a built frontend/dist the SPA
    # catch-all would answer 200 for any path and mask a lingering Swagger UI.
    app = create_app()
    assert all(getattr(r, "path", None) not in ("/docs", "/redoc") for r in app.routes)
