"""Scout 洞见端点 — 分档洞见 + 编码在模块里的方法论本体,离线只读。

读 committed ``research/insights/``(``quant insights`` CLI 按日生成,agent 轮
curated 洞见写同一存储)。缺目录/空目录降级为空表 200,永不 500。

**建票只走 agent / CLI**(qs-frb 决策回滚,#296 审计):web 控制台只读洞见,不再
提供建票端点——建票的唯一入口是 ADR-0005 triage 漏斗(agent 复审 verdict →
``triage._file_bd_ticket``,带 external-ref + write-once verdict 记录)。已由 agent/CLI
建好的 ``ticket_id`` 仍在下表只读展示。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi import APIRouter

from quant.scout.insights import CATEGORIES, load_insights
from quant.web.schemas import (
    InsightCategory,
    InsightsResponse,
    Table,
)
from quant.web.serialize import frame_to_table

router = APIRouter()

# Module-level so tests can point it at a tmp_path to exercise the empty state.
_INSIGHTS_ROOT = Path("research/insights")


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
