"""Spec for the findings (研究结论) + changelog (更新日志) endpoints.

Both are static/near-static reads — findings is a hardcoded DataFrame mirrored verbatim
from the Streamlit ``tab_findings`` block, changelog reads the committed
``docs/changelog.md``. Neither touches the network or a mutable store.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_findings_endpoint_returns_the_eight_static_rows() -> None:
    resp = _client().get("/api/reports/findings")

    assert resp.status_code == 200
    body = resp.json()

    table = body["table"]
    assert table["columns"] == ["方向", "结论", "状态", "关键数字"]
    assert len(table["rows"]) == 8

    directions = [row[0] for row in table["rows"]]
    assert "跨截面动量 L/S" in directions
    assert "日内 per-minute" in directions

    assert isinstance(body["notes_md"], str)
    assert "延伸阅读" in body["notes_md"]


def test_changelog_endpoint_reads_the_committed_file() -> None:
    resp = _client().get("/api/reports/changelog")

    assert resp.status_code == 200
    body = resp.json()

    assert body["present"] is True
    assert isinstance(body["markdown"], str)
    assert len(body["markdown"]) > 0


def test_changelog_endpoint_absent_file_is_safe_200(tmp_path: object) -> None:
    """A missing docs/changelog.md must degrade to an empty, present=False body, never a 500."""
    import quant.web.routers.pages as pages_router

    original = pages_router._CHANGELOG_PATH
    pages_router._CHANGELOG_PATH = tmp_path / "no-such-changelog.md"  # type: ignore[assignment]
    try:
        resp = _client().get("/api/reports/changelog")
    finally:
        pages_router._CHANGELOG_PATH = original

    assert resp.status_code == 200
    body = resp.json()
    assert body == {"markdown": "", "present": False}
