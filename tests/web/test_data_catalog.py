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


def test_bars_available_on_a_provisioned_root(monkeypatch, tmp_path) -> None:
    # hermetic: seed one symbol into a tmp store — the catalog must report bars
    # available wherever the resolved baseline cache actually holds data
    import pandas as pd

    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore
    from quant.web import datasets

    store = CsvBarStore(root=tmp_path)
    ts = pd.date_range("2024-01-01", periods=5, freq="B", tz="UTC")
    store.write_bars(
        Symbol.parse("us.stock.ZZZ"),
        "1d",
        pd.DataFrame({"ts": ts, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}),
    )
    monkeypatch.setattr(datasets, "_bar_store", lambda: CsvBarStore(root=tmp_path))
    ds = _datasets()
    assert ds["bars"]["available"] is True


def test_committed_macro_dataset_is_available_here() -> None:
    # macro stays git-committed (market_data/macro) — available on a fresh checkout
    ds = _datasets()
    assert ds["macro"]["available"] is True


def test_fornax_only_panels_are_unavailable_with_reason(monkeypatch) -> None:
    # hermetic: force the data-tier probes to "absent" (CI may run on a host that
    # actually has the roots, e.g. fornax runners) — the catalog must say so, not lie.
    from quant.web import datasets

    monkeypatch.setattr(datasets, "_raw_has", lambda exchange: False)
    monkeypatch.setattr(datasets, "_cn_available", lambda: False)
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
