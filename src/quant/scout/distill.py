"""Scout LLM distill rails — select auto tier1/2 queue, quota, idempotent curated write.

Agent (outside CI) reads the queue and supplies distilled body / next_action; this
module never imports an LLM client or opens a network socket. See
``docs/superpowers/plans/2026-07-18-scout-fanout/tasks/09-qs-8k4-llm-distill-design.md``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from quant.scout.insights import Insight, insight_id, load_insights, post_insight

_DISTILL_SOURCE_PREFIX = "distill:"


@dataclass(frozen=True)
class DistillCandidate:
    """One auto insight eligible for agent distillation."""

    insight_id: str
    date: str
    category: str
    tier: int
    title: str
    body: str
    source: str
    origin: str


@dataclass(frozen=True)
class DistillPlan:
    """Quota-capped distill batch plus skip counters for routine telemetry."""

    candidates: tuple[DistillCandidate, ...]
    skipped_already: int
    skipped_tier: int
    skipped_origin: int
    quota: int


def distill_key(insight: Insight | Mapping[str, object]) -> str:
    """Stable link from an auto insight to its curated distill record."""
    return insight_id(insight)


def _as_insights(insights: Sequence[Insight] | pd.DataFrame) -> list[Insight]:
    if isinstance(insights, pd.DataFrame):
        if insights.empty:
            return []
        out: list[Insight] = []
        for row in insights.to_dict(orient="records"):
            out.append(
                Insight(
                    date=str(row["date"]),
                    category=str(row["category"]),
                    tier=int(row["tier"]),
                    title=str(row["title"]),
                    body=str(row.get("body", "")),
                    source=str(row["source"]),
                    origin=str(row["origin"]),
                    next_action=str(row.get("next_action", "")),
                    module=str(row.get("module", "")),
                    ticket_id=str(row.get("ticket_id", "")),
                )
            )
        return out
    return list(insights)


def _existing_distill_keys(*, root: Path | None) -> set[str]:
    df = load_insights(root=root)
    if df.empty:
        return set()
    keys: set[str] = set()
    for src in df.loc[df["origin"].astype(str) == "curated", "source"].astype(str):
        if src.startswith(_DISTILL_SOURCE_PREFIX):
            keys.add(src.removeprefix(_DISTILL_SOURCE_PREFIX))
    return keys


def select_distill_queue(
    insights: Sequence[Insight] | pd.DataFrame,
    *,
    max_tier: int = 2,
    quota: int = 5,
    root: Path | None = None,
    already: Iterable[str] | None = None,
) -> DistillPlan:
    """Pick auto-origin insights with ``tier <= max_tier``, not yet distilled, up to ``quota``.

    Prefer lower tier (1 before 2), then stable title order. Never calls an LLM.
    """
    if quota < 0:
        raise ValueError(f"quota must be >= 0, got {quota}")
    done = set(already) if already is not None else _existing_distill_keys(root=root)
    skipped_already = skipped_tier = skipped_origin = 0
    pool: list[DistillCandidate] = []
    for insight in _as_insights(insights):
        origin = insight.origin
        if not origin.startswith("auto"):
            skipped_origin += 1
            continue
        if insight.tier > max_tier:
            skipped_tier += 1
            continue
        key = distill_key(insight)
        if key in done:
            skipped_already += 1
            continue
        pool.append(
            DistillCandidate(
                insight_id=key,
                date=insight.date,
                category=insight.category,
                tier=insight.tier,
                title=insight.title,
                body=insight.body,
                source=insight.source,
                origin=origin,
            )
        )
    pool.sort(key=lambda c: (c.tier, c.title, c.insight_id))
    chosen = tuple(pool[:quota])
    return DistillPlan(
        candidates=chosen,
        skipped_already=skipped_already,
        skipped_tier=skipped_tier,
        skipped_origin=skipped_origin,
        quota=quota,
    )


def commit_distill(
    insight: Insight | DistillCandidate,
    *,
    body: str,
    next_action: str = "",
    module: str = "",
    root: Path | None = None,
) -> Path:
    """Write a curated distill via :func:`post_insight`; idempotent on ``distill:<key>``."""
    if isinstance(insight, DistillCandidate):
        date, category, title = insight.date, insight.category, insight.title
        key = insight.insight_id
    else:
        date, category, title = insight.date, insight.category, insight.title
        key = distill_key(insight)
    return post_insight(
        date=date,
        category=category,
        title=title,
        body=body,
        source=f"{_DISTILL_SOURCE_PREFIX}{key}",
        next_action=next_action,
        module=module,
        root=root,
    )
