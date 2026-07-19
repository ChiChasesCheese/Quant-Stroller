"""Spec for the /api/reports/warehouse endpoint — live data-warehouse status report.

Read-only, network-free: builds from the committed config/data_contracts + an optional
fornax inventory pointed at by QUANT_WAREHOUSE_INVENTORY. Absent env / off-host degrades
to the declared-only view — a 200 with ``inventory_available: false``, never a 500.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_warehouse_endpoint_declared_only_off_host(monkeypatch: object) -> None:
    monkeypatch.delenv("QUANT_WAREHOUSE_INVENTORY", raising=False)  # type: ignore[attr-defined]
    resp = _client().get("/api/reports/warehouse")

    assert resp.status_code == 200
    body = resp.json()
    assert body["inventory_available"] is False
    assert body["summary"]["n_contracts"] >= 30
    assert isinstance(body["contracts"], list)
    assert {"markets", "monitoring"} <= set(body)


def test_warehouse_endpoint_reads_inventory_env(monkeypatch: object, tmp_path: Path) -> None:
    inv = tmp_path / "inv.json"
    inv.write_text(
        json.dumps(
            {
                "as_of": "2026-07-18T03:00:00+00:00",
                "host": "fornax",
                "axes": {"eod": {"files": 5511, "mb": 1843.2, "max_date": "2026-07-17"}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("QUANT_WAREHOUSE_INVENTORY", str(inv))  # type: ignore[attr-defined]
    resp = _client().get("/api/reports/warehouse")

    assert resp.status_code == 200
    body = resp.json()
    assert body["inventory_available"] is True
    assert body["host"] == "fornax"
    # the ``eod`` zone bridges to us.eod by path token -> at least one materialized contract
    assert body["summary"]["n_reachable"] >= 1
