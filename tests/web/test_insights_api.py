"""Spec for the scout-insights endpoint — 分档洞见 + 方法论本体,离线只读、缺目录安全。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_insights_endpoint_serves_tiers_and_methodology() -> None:
    resp = _client().get("/api/reports/insights")

    assert resp.status_code == 200
    body = resp.json()
    cats = body["categories"]
    assert [c["key"] for c in cats][:3] == ["capacity_niche", "data_axis", "structure_window"]
    assert all(c["what_to_look_for"] and c["rationale"] for c in cats)
    assert cats[-1]["tier"] == 3  # 公式空间垫底
    # committed research/insights 已有 2026-07-08 首日归档
    assert "2026-07-08" in body["days"]
    cols = body["table"]["columns"]
    for required in ("date", "tier", "category", "origin", "title", "next_action", "ticket_id"):
        assert required in cols


def test_insights_missing_root_is_safe_200(tmp_path: Path) -> None:
    import quant.web.routers.insights as ins

    orig = ins._INSIGHTS_ROOT
    ins._INSIGHTS_ROOT = tmp_path / "nope"
    try:
        resp = _client().get("/api/reports/insights")
    finally:
        ins._INSIGHTS_ROOT = orig

    assert resp.status_code == 200
    body = resp.json()
    assert body["days"] == []
    assert body["table"] == {"columns": [], "rows": []}
    assert len(body["categories"]) == 6
