"""Spec for the data catalog — availability reported truthfully per data root."""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _datasets() -> dict[str, dict[str, object]]:
    resp = TestClient(create_app()).get("/api/data/catalog")
    assert resp.status_code == 200
    return {d["id"]: d for d in resp.json()["datasets"]}


def test_catalog_lists_all_registered_datasets() -> None:
    ids = set(_datasets())
    assert {
        "bars",
        "panel.us_stock",
        "panel.cn_stock",
        "panel.fx_spot",
        "panel.crypto_spot",
        "macro",
    } <= ids


def test_committed_baseline_datasets_are_available_here() -> None:
    ds = _datasets()
    assert ds["bars"]["available"] is True
    assert ds["macro"]["available"] is True


def test_fornax_only_panels_are_unavailable_here_with_reason() -> None:
    # This sandbox has no lake / jqdata roots — the catalog must say so, not lie.
    ds = _datasets()
    for panel_id in ("panel.us_stock", "panel.cn_stock", "panel.fx_spot", "panel.crypto_spot"):
        assert ds[panel_id]["available"] is False
        assert ds[panel_id]["unavailable_reason"]


def test_bars_reports_unavailable_on_empty_root(monkeypatch, tmp_path) -> None:
    from quant.data.storage.csv_store import CsvBarStore
    from quant.web import datasets

    monkeypatch.setattr(datasets, "_bar_store", lambda: CsvBarStore(root=tmp_path))
    ds = _datasets()
    assert ds["bars"]["available"] is False
