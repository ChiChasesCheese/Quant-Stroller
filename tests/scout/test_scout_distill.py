"""Hermetic rails for qs-8k4 LLM distill loop — no network, no LLM client."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.scout.distill import (
    commit_distill,
    distill_key,
    select_distill_queue,
)
from quant.scout.insights import Insight, insight_id, load_insights, save_insights


def _auto(
    *,
    title: str,
    tier: int = 1,
    category: str = "data_axis",
    origin: str = "auto:arxiv",
    source: str = "https://example.com/a",
    date: str = "2026-07-18",
) -> Insight:
    return Insight(
        date=date,
        category=category,
        tier=tier,
        title=title,
        body="auto body",
        source=source,
        origin=origin,
    )


def test_select_queue_keeps_only_auto_tier1_and_2() -> None:
    items = [
        _auto(title="t1", tier=1, source="s1"),
        _auto(title="t2", tier=2, category="execution", source="s2"),
        _auto(title="t3", tier=3, category="formula_space", source="s3"),
        Insight(
            date="2026-07-18",
            category="data_axis",
            tier=1,
            title="already curated",
            body="x",
            source="session",
            origin="curated",
        ),
    ]

    plan = select_distill_queue(items, quota=10)

    titles = {c.title for c in plan.candidates}
    assert titles == {"t1", "t2"}
    assert plan.skipped_tier == 1
    assert plan.skipped_origin == 1


def test_select_queue_respects_quota_and_prefers_lower_tier() -> None:
    items = [
        _auto(title="tier2-a", tier=2, category="execution", source="a"),
        _auto(title="tier1-a", tier=1, source="b"),
        _auto(title="tier1-b", tier=1, source="c"),
        _auto(title="tier2-b", tier=2, category="execution", source="d"),
    ]

    plan = select_distill_queue(items, quota=2)

    assert len(plan.candidates) == 2
    assert [c.tier for c in plan.candidates] == [1, 1]
    assert plan.quota == 2


def test_select_queue_skips_already_distilled(tmp_path: Path) -> None:
    auto = _auto(title="need distill", source="https://ar.xiv/1")
    save_insights([auto], root=tmp_path)
    key = distill_key(auto)
    # prior curated distill for this auto insight
    commit_distill(
        auto,
        body="distilled once",
        next_action="file ticket",
        module="data",
        root=tmp_path,
    )

    plan = select_distill_queue(
        [auto, _auto(title="fresh", source="https://ar.xiv/2")],
        quota=5,
        root=tmp_path,
    )

    assert [c.title for c in plan.candidates] == ["fresh"]
    assert plan.skipped_already == 1
    assert key == distill_key(auto)


def test_commit_distill_writes_curated_with_distill_source(tmp_path: Path) -> None:
    auto = _auto(title="satellite data axis", source="https://ar.xiv/sat")
    path = commit_distill(
        auto,
        body="propshop: track vendor PIT fields",
        next_action="audit raw vendor schema",
        module="data",
        root=tmp_path,
    )

    assert path.exists()
    df = load_insights(root=tmp_path)
    row = df.iloc[0]
    assert row["origin"] == "curated"
    assert row["tier"] == 1
    assert row["source"] == f"distill:{distill_key(auto)}"
    assert row["next_action"] == "audit raw vendor schema"
    assert row["module"] == "data"
    # curated id must not collide with the auto item id
    assert (
        insight_id(
            Insight(
                date=auto.date,
                category=auto.category,
                tier=auto.tier,
                title=auto.title,
                body=auto.body,
                source=auto.source,
                origin=auto.origin,
            )
        )
        != path.stem
    )


def test_commit_distill_is_idempotent(tmp_path: Path) -> None:
    auto = _auto(title="idempotent", source="s-idem")
    first = commit_distill(auto, body="v1", root=tmp_path)
    second = commit_distill(auto, body="v2 should not overwrite", root=tmp_path)

    assert first == second
    df = load_insights(root=tmp_path)
    assert len(df) == 1
    assert df.iloc[0]["body"] == "v1"


def test_select_queue_accepts_dataframe() -> None:
    items = [_auto(title="from-df", source="sdf")]
    df = pd.DataFrame(
        [
            {
                "date": i.date,
                "category": i.category,
                "tier": i.tier,
                "title": i.title,
                "body": i.body,
                "source": i.source,
                "origin": i.origin,
                "next_action": "",
                "module": "",
                "ticket_id": "",
            }
            for i in items
        ]
    )
    plan = select_distill_queue(df, quota=3)
    assert len(plan.candidates) == 1
    assert plan.candidates[0].title == "from-df"
