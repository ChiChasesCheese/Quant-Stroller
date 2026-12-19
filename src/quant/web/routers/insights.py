"""Scout insights endpoint -- tiered insights + the methodology encoded in the module, offline
and read-only.

Reads the committed ``research/insights/`` (generated daily by the ``quant insights`` CLI; the
agent round writes curated insights to the same store). A missing or empty directory degrades
to an empty table with 200, never 500.

**Tickets are filed only via agent / CLI** (qs-frb decision rollback, #296 audit): the web
console only reads insights and no longer offers a ticket-filing endpoint -- the sole entry
point is the ADR-0005 triage funnel (agent re-review verdict ->
``triage._file_bd_ticket``, with external-ref + a write-once verdict record). A ``ticket_id``
already filed by the agent/CLI is still shown read-only in the table below.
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
