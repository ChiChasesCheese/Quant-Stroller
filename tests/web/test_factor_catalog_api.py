"""Spec for the factor-catalog endpoint — the full factor library, offline, guarded.

The endpoint serves quant.alpha.catalog verbatim: every factor from every loadable
source (generator pool always; ta_cn zoos when the extra is installed; scouted paper
candidates when the JSON exists), joined with the committed ledger. Missing inputs
must degrade to fewer rows / empty skips — never a 500.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_factor_catalog_endpoint_serves_full_table() -> None:
    resp = _client().get("/api/reports/factor-catalog")

    assert resp.status_code == 200
    body = resp.json()

    cols = body["table"]["columns"]
    for required in ("id", "name", "family", "origin", "tags", "status", "formula", "source"):
        assert required in cols
    rows = body["table"]["rows"]
    assert len(rows) > 100  # at minimum the generator pool

    counts = body["counts"]
    assert counts["total"] == len(rows)
    assert counts["tested"] + counts["untested"] == counts["total"]
    assert "generator" in counts["origins"]
    assert counts["origins"].get("qlib_alpha158") == 158  # committed qlib_expressions.json
    assert counts["origins"].get("qlib_alpha360") == 360

    assert isinstance(body["skipped_sources"], dict)
    assert set(body["skipped_sources"]) <= {"alpha101", "alpha191", "ta", "tsfresh"}


def test_factor_catalog_missing_ledger_and_candidates_is_safe_200(tmp_path: Path) -> None:
    import quant.web.routers.factor_catalog as fc

    orig_ledger, orig_cand = fc._LEDGER_ROOT, fc._CANDIDATES_PATH
    fc._LEDGER_ROOT = tmp_path / "no-ledger"
    fc._CANDIDATES_PATH = tmp_path / "no-candidates.json"
    try:
        resp = _client().get("/api/reports/factor-catalog")
    finally:
        fc._LEDGER_ROOT, fc._CANDIDATES_PATH = orig_ledger, orig_cand

    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"]["tested"] == 0
    assert body["counts"]["total"] == len(body["table"]["rows"]) > 100
