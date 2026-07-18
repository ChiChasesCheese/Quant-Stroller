"""Scout 洞见端点 — 分档洞见 + 编码在模块里的方法论本体,离线只读。

读 committed ``research/insights/``(``quant insights`` CLI 按日生成,agent 轮
curated 洞见写同一存储)。缺目录/空目录降级为空表 200,永不 500。
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, HTTPException

from quant.scout.backlog import BeadsUnavailableError, file_ticket
from quant.scout.insights import CATEGORIES, attach_ticket, insight_id, load_insights
from quant.web.schemas import (
    InsightCategory,
    InsightsResponse,
    InsightTicketRequest,
    InsightTicketResponse,
    Table,
)
from quant.web.serialize import frame_to_table

router = APIRouter()

# Module-level so tests can point it at a tmp_path to exercise the empty state.
_INSIGHTS_ROOT = Path("research/insights")

#: 历史 md 兜底记录(已退役通道)仍可能残留在 item JSON 里——当作「没票」放行重试 bd。
_MD_FALLBACK_PREFIX = "md-fallback:"


def _is_md_fallback(ticket_id: str) -> bool:
    return ticket_id.startswith(_MD_FALLBACK_PREFIX) or ticket_id.endswith(".md")


_COLS = [
    "date",
    "tier",
    "category",
    "origin",
    "title",
    "body",
    "source",
    "next_action",
    "module",
    "ticket_id",
]


@router.get("/insights", response_model=InsightsResponse)
def insights_report() -> InsightsResponse:
    """全部洞见(新日期在前、档内 tier 升序)+ 六档方法论。"""
    try:
        df = load_insights(root=_INSIGHTS_ROOT)
    except Exception:
        df = pd.DataFrame()
    if not df.empty:
        df = df.sort_values(["date", "tier"], ascending=[False, True])[_COLS]
        days = sorted(df["date"].unique().tolist(), reverse=True)
        table = Table.model_validate(frame_to_table(df))
    else:
        days = []
        table = Table(columns=[], rows=[])
    return InsightsResponse(
        table=table,
        categories=[
            InsightCategory(
                key=c.key,
                label=c.label,
                tier=c.tier,
                what_to_look_for=c.what_to_look_for,
                rationale=c.rationale,
            )
            for c in sorted(CATEGORIES.values(), key=lambda c: (c.tier, c.key))
        ],
        days=days,
    )


@router.post("/insights/ticket", response_model=InsightTicketResponse)
def file_insight_ticket(req: InsightTicketRequest) -> InsightTicketResponse:
    """File one curated next_action as a beads ticket, then attach its id to the item JSON."""
    iid = insight_id(req.model_dump())
    path = _INSIGHTS_ROOT / "items" / f"{iid}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="insight item not found")
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="insight item is not readable JSON") from exc
    if not isinstance(row, dict):
        raise HTTPException(status_code=400, detail="insight item is not an object")

    if row.get("origin") != "curated":
        raise HTTPException(status_code=400, detail="only curated insights can file tickets")
    next_action = str(row.get("next_action") or "").strip()
    if not next_action:
        raise HTTPException(status_code=400, detail="curated insight is missing next_action")
    module = str(row.get("module") or "").strip()
    if not module:
        raise HTTPException(status_code=400, detail="curated insight is missing module")

    existing_ticket = str(row.get("ticket_id") or "").strip()
    if existing_ticket and not _is_md_fallback(existing_ticket):
        return InsightTicketResponse(insight_id=iid, ticket_id=existing_ticket)
    # md 兜底记录不算真票:放行重试,bd 恢复后本次 POST 直接升级成真 ticket_id

    title = str(row.get("title") or "").strip()
    body = str(row.get("body") or "").strip()
    source = str(row.get("source") or "").strip()
    date = str(row.get("date") or "").strip()
    try:
        ticket_id = file_ticket(
            module,
            title=title,
            body=f"{body}\n\n下一步: {next_action}".strip(),
            source=source,
            date=date,
        )
    except BeadsUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if _is_md_fallback(ticket_id):
        # file_ticket 不再返回 md 路径;防御性保留,避免把假 id 当成真票缓存
        raise HTTPException(
            status_code=503,
            detail="bd returned a legacy markdown path; install beads and retry",
        )
    attach_ticket(iid, ticket_id, root=_INSIGHTS_ROOT)
    return InsightTicketResponse(insight_id=iid, ticket_id=ticket_id)
