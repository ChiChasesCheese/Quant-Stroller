"""Spec for the scout-insights endpoint — 分档洞见 + 方法论本体,离线只读、缺目录安全。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from quant.scout.insights import Insight, insight_id, load_insights, post_insight, save_insights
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


def test_ticket_endpoint_files_and_attaches_curated_next_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import quant.web.routers.insights as ins

    monkeypatch.setattr(ins, "_INSIGHTS_ROOT", tmp_path)
    calls: list[dict[str, str]] = []

    def fake_file_ticket(module: str, *, title: str, body: str, source: str, date: str) -> str:
        calls.append(
            {"module": module, "title": title, "body": body, "source": source, "date": date}
        )
        return "qs-frb"

    monkeypatch.setattr(ins, "file_ticket", fake_file_ticket)
    post_insight(
        date="2026-07-18",
        category="data_axis",
        title="EODHD earnings 数据轴",
        body="PEAD 卡在 earnings 历史",
        source="session:pead",
        next_action="拉一月 All-In-One earnings",
        module="data",
        root=tmp_path,
    )
    payload = {
        "date": "2026-07-18",
        "origin": "curated",
        "title": "EODHD earnings 数据轴",
        "source": "session:pead",
    }

    first = _client().post("/api/reports/insights/ticket", json=payload)
    second = _client().post("/api/reports/insights/ticket", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["insight_id"] == insight_id(payload)
    assert first.json()["ticket_id"] == "qs-frb"
    assert second.json()["ticket_id"] == "qs-frb"
    assert len(calls) == 1
    assert calls[0]["module"] == "data"
    assert "下一步: 拉一月 All-In-One earnings" in calls[0]["body"]
    df = load_insights(root=tmp_path)
    assert df.iloc[0]["ticket_id"] == "qs-frb"


def test_ticket_endpoint_marks_md_fallback_and_upgrades_on_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """bd 缺席时 file_ticket 返回 md 路径——不是真票:带 md-fallback: 前缀存/回传
    (UI 可标注降级),幂等闸放行后续 POST 重试 bd 并升级成真 ticket_id。"""
    import quant.web.routers.insights as ins

    monkeypatch.setattr(ins, "_INSIGHTS_ROOT", tmp_path)
    returns = iter(["research/backlog/data.md", "qs-real1"])
    calls: list[str] = []

    def fake_file_ticket(module: str, *, title: str, body: str, source: str, date: str) -> str:
        calls.append(module)
        return next(returns)

    monkeypatch.setattr(ins, "file_ticket", fake_file_ticket)
    post_insight(
        date="2026-07-18",
        category="data_axis",
        title="降级落账再升级",
        body="b",
        source="session:fallback",
        next_action="重试 bd",
        module="data",
        root=tmp_path,
    )
    payload = {
        "date": "2026-07-18",
        "origin": "curated",
        "title": "降级落账再升级",
        "source": "session:fallback",
    }

    first = _client().post("/api/reports/insights/ticket", json=payload)

    assert first.status_code == 200
    assert first.json()["ticket_id"] == "md-fallback:research/backlog/data.md"
    iid = insight_id(payload)
    df = load_insights(root=tmp_path)
    assert df.iloc[0]["ticket_id"] == "md-fallback:research/backlog/data.md"

    # 第二次 POST:md 兜底不算真票 -> 重试 bd,升级为真 ticket_id
    second = _client().post("/api/reports/insights/ticket", json=payload)

    assert second.status_code == 200
    assert second.json()["ticket_id"] == "qs-real1"
    assert calls == ["data", "data"]
    assert load_insights(root=tmp_path).iloc[0]["ticket_id"] == "qs-real1"

    # 真票之后幂等闸闭合:不再触碰 file_ticket
    third = _client().post("/api/reports/insights/ticket", json=payload)
    assert third.json()["ticket_id"] == "qs-real1"
    assert calls == ["data", "data"]
    assert third.json()["insight_id"] == iid


def test_ticket_endpoint_retries_legacy_unprefixed_md_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """前缀化之前存进 item JSON 的裸 md 路径(历史卡死态)同样放行重试并升级。"""
    import quant.web.routers.insights as ins
    from quant.scout.insights import attach_ticket

    monkeypatch.setattr(ins, "_INSIGHTS_ROOT", tmp_path)
    monkeypatch.setattr(ins, "file_ticket", lambda module, **kwargs: "qs-upgraded")
    post_insight(
        date="2026-07-18",
        category="data_axis",
        title="历史裸 md 记录",
        body="b",
        source="session:legacy",
        next_action="重试 bd",
        module="data",
        root=tmp_path,
    )
    payload = {
        "date": "2026-07-18",
        "origin": "curated",
        "title": "历史裸 md 记录",
        "source": "session:legacy",
    }
    attach_ticket(insight_id(payload), "research/backlog/data.md", root=tmp_path)

    resp = _client().post("/api/reports/insights/ticket", json=payload)

    assert resp.status_code == 200
    assert resp.json()["ticket_id"] == "qs-upgraded"
    assert load_insights(root=tmp_path).iloc[0]["ticket_id"] == "qs-upgraded"


def test_ticket_endpoint_requires_curated_next_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import quant.web.routers.insights as ins

    monkeypatch.setattr(ins, "_INSIGHTS_ROOT", tmp_path)
    missing_next = {
        "date": "2026-07-18",
        "origin": "curated",
        "title": "missing next",
        "source": "session:x",
    }
    post_insight(
        date=missing_next["date"],
        category="data_axis",
        title=missing_next["title"],
        body="b",
        source=missing_next["source"],
        module="data",
        root=tmp_path,
    )
    auto = Insight(
        date="2026-07-18",
        category="data_axis",
        tier=1,
        title="auto row",
        body="b",
        source="https://x",
        origin="auto:arxiv",
        next_action="should not file",
        module="data",
    )
    save_insights([auto], root=tmp_path)

    missing_resp = _client().post("/api/reports/insights/ticket", json=missing_next)
    auto_resp = _client().post(
        "/api/reports/insights/ticket",
        json={
            "date": auto.date,
            "origin": auto.origin,
            "title": auto.title,
            "source": auto.source,
        },
    )

    assert missing_resp.status_code == 400
    assert missing_resp.json()["detail"] == "curated insight is missing next_action"
    assert auto_resp.status_code == 400
    assert auto_resp.json()["detail"] == "only curated insights can file tickets"
