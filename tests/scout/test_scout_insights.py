"""Spec for quant.scout.insights -- the methodology-encoding insight layer (tiered / archived by day
/ inspectable).

Tiering is not label decoration, it is pricing of the search budget: the formula space (tier 3)
was falsified by the 282 verdicts of the 2026-07-08 factor-library campaign, so automatic insights
push it to the lowest tier; the high tiers are kept for data axes / capacity corners / structural
windows -- the things "you don't know you don't know" hide in input space and structure space, not
in transform space.
"""

from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from quant.scout.insights import (
    CATEGORIES,
    Insight,
    attach_ticket,
    classify,
    daily_digest,
    insight_id,
    load_insights,
    post_insight,
    save_insights,
)
from quant.scout.models import ArxivPaper, GitHubRepo
from quant.scout.sources import ScoutResult


def _paper(title: str, summary: str = "") -> ArxivPaper:
    return ArxivPaper(
        arxiv_id="2607.00001",
        title=title,
        summary=summary,
        authors=("A",),
        categories=("q-fin.TR",),
        published="2026-07-08T00:00:00Z",
        updated="2026-07-08T00:00:00Z",
        url="https://arxiv.org/abs/2607.00001",
    )


# ------------------------------------------------------------------ taxonomy


def test_taxonomy_prices_formula_space_lowest() -> None:
    assert set(CATEGORIES) == {
        "data_axis",
        "capacity_niche",
        "structure_window",
        "who_knows_what",
        "execution",
        "formula_space",
    }
    assert CATEGORIES["data_axis"].tier == 1
    assert CATEGORIES["capacity_niche"].tier == 1
    assert CATEGORIES["structure_window"].tier == 1
    assert CATEGORIES["execution"].tier == 2
    assert CATEGORIES["formula_space"].tier == 3
    # the methodology travels with the tier: every tier must spell out "what to look for" and "why"
    for c in CATEGORIES.values():
        assert c.what_to_look_for and c.rationale


def test_classify_routes_by_methodology_keywords() -> None:
    assert classify("A new satellite imagery dataset for retail flows") == "data_axis"
    assert classify("Microcap illiquidity premium and capacity constraints") == "capacity_niche"
    assert classify("Tick size regime change after the 2026 rule amendment") == "structure_window"
    assert classify("13F holdings clustering of hedge funds") == "who_knows_what"
    assert classify("Transaction cost and market impact of order splitting") == "execution"
    # default tier: pure formula / factor papers -> archive tier
    assert classify("Yet another momentum factor with rank transforms") == "formula_space"


# ------------------------------------------------------------------ digest


def test_daily_digest_tags_and_tiers_scout_items() -> None:
    result = ScoutResult(
        papers=[
            _paper("A consolidated corporate filings dataset with PIT timestamps"),
            _paper("Novel reversal alpha via wavelet rank"),
        ],
        repos=[
            GitHubRepo(
                full_name="x/limit-order-book-sim",
                description="execution cost simulator with realistic market impact",
                url="https://github.com/x/lob",
                stars=100,
                pushed_at="2026-07-08",
                language="Python",
            )
        ],
    )

    insights = daily_digest("2026-07-08", result)

    assert len(insights) == 3
    by_title = {i.title: i for i in insights}
    filing = by_title["A consolidated corporate filings dataset with PIT timestamps"]
    assert filing.category == "data_axis" and filing.tier == 1
    assert filing.origin == "auto:arxiv"
    assert by_title["Novel reversal alpha via wavelet rank"].tier == 3
    assert by_title["x/limit-order-book-sim"].category == "execution"
    assert all(i.date == "2026-07-08" for i in insights)


# ------------------------------------------------------------------ store


def test_save_load_roundtrip_and_daily_files(tmp_path: Path) -> None:
    a = Insight(
        date="2026-07-08",
        category="data_axis",
        tier=1,
        title="t1",
        body="b",
        source="https://x",
        origin="auto:arxiv",
    )
    paths = save_insights([a], root=tmp_path)

    expected_id = hashlib.sha1(b"2026-07-08|auto:arxiv|t1|https://x").hexdigest()[:12]
    assert paths == [tmp_path / "items" / f"{expected_id}.json"]
    assert not (tmp_path / "2026-07-08.json").exists()
    df = load_insights(root=tmp_path)
    assert len(df) == 1
    assert df.iloc[0]["category"] == "data_axis"
    assert list(df.columns) == [
        "date",
        "category",
        "tier",
        "title",
        "body",
        "source",
        "origin",
        "next_action",
        "module",
        "ticket_id",
    ]
    assert df.iloc[0]["next_action"] == ""
    assert df.iloc[0]["module"] == ""
    assert df.iloc[0]["ticket_id"] == ""


def test_save_is_idempotent_by_stable_item_id(tmp_path: Path) -> None:
    a = Insight("2026-07-08", "data_axis", 1, "same title", "b", "s", "auto:arxiv")
    expected = hashlib.sha1(b"2026-07-08|auto:arxiv|same title|s").hexdigest()[:12]
    assert insight_id(a) == expected

    first = save_insights([a], root=tmp_path)
    second = save_insights([a], root=tmp_path)  # a rerun does not duplicate

    assert first == [tmp_path / "items" / f"{expected}.json"]
    assert second == []
    assert len(load_insights(root=tmp_path)) == 1


def test_post_insight_curated_entry(tmp_path: Path) -> None:
    """Insights distilled by an agent round go through the same storage -- origin=curated, tier set
    by the category."""
    post_insight(
        date="2026-07-08",
        category="capacity_niche",
        title="zz2000 微盘月频角落尚无覆盖",
        body="城堡做不了 <$5M 容量;下一步:zz2000 宽度实测。",
        source="session:factor-catalog",
        next_action="zz2000 宽度实测",
        module="strategy-research",
        root=tmp_path,
    )

    df = load_insights(root=tmp_path)
    assert df.iloc[0]["origin"] == "curated"
    assert df.iloc[0]["tier"] == 1
    assert df.iloc[0]["next_action"] == "zz2000 宽度实测"
    assert df.iloc[0]["module"] == "strategy-research"
    assert df.iloc[0]["ticket_id"] == ""


def test_attach_ticket_patches_only_item_ticket_id(tmp_path: Path) -> None:
    insight = Insight(
        date="2026-07-08",
        category="data_axis",
        tier=1,
        title="earnings 数据轴",
        body="PEAD 线缺燃料",
        source="session:pead",
        origin="curated",
        next_action="拉 EODHD earnings 历史",
        module="data",
    )
    [path] = save_insights([insight], root=tmp_path)
    iid = insight_id(insight)

    attach_ticket(iid, "qs-frb", root=tmp_path)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["ticket_id"] == "qs-frb"
    assert payload["next_action"] == "拉 EODHD earnings 历史"
    assert load_insights(root=tmp_path).iloc[0]["ticket_id"] == "qs-frb"


def test_stale_lock_file_does_not_block_item_write(tmp_path: Path) -> None:
    """An orphan .lock left by SIGKILL must not make saving a silent no-op forever (with nothing on
    disk)."""
    a = Insight("2026-07-08", "data_axis", 1, "locked once", "b", "s", "auto:arxiv")
    iid = insight_id(a)
    items = tmp_path / "items"
    items.mkdir(parents=True)
    (items / f".{iid}.json.lock").touch()  # orphan lock from an old-mechanism crash

    written = save_insights([a], root=tmp_path)

    assert written == [items / f"{iid}.json"]
    df = load_insights(root=tmp_path)
    assert df.iloc[0]["title"] == "locked once"


def test_load_missing_root_is_empty(tmp_path: Path) -> None:
    df = load_insights(root=tmp_path / "nope")
    assert df.empty


def test_load_insights_skips_corrupt_json(tmp_path: Path) -> None:
    """A bad day file must not abort the whole load — skip and keep good rows."""
    (tmp_path / "2026-07-08.json").write_text("{not-json")
    good = Insight(
        date="2026-07-09",
        category="data_axis",
        tier=1,
        title="ok row",
        body="b",
        source="https://x",
        origin="auto:arxiv",
    )
    save_insights([good], root=tmp_path)
    df = load_insights(root=tmp_path)
    assert len(df) == 1
    assert df.iloc[0]["title"] == "ok row"


def test_load_insights_reads_legacy_day_backfill(tmp_path: Path) -> None:
    """Legacy day aggregates are read-only backfill and must remain visible."""
    (tmp_path / "2026-07-08.json").write_text(
        """[
  {
    "date": "2026-07-08",
    "category": "data_axis",
    "tier": 1,
    "title": "legacy row",
    "body": "b",
    "source": "legacy",
    "origin": "curated"
  }
]""",
        encoding="utf-8",
    )

    df = load_insights(root=tmp_path)

    assert len(df) == 1
    assert df.iloc[0]["title"] == "legacy row"


def test_load_insights_unions_legacy_and_items_with_dedupe(tmp_path: Path) -> None:
    """Mixed stores should serve old readers while avoiding duplicate logical insights."""
    legacy = Insight("2026-07-08", "data_axis", 1, "duplicate", "legacy", "s1", "curated")
    (tmp_path / "2026-07-08.json").write_text(json.dumps([legacy.__dict__]), encoding="utf-8")
    save_insights(
        [
            Insight("2026-07-08", "data_axis", 1, "duplicate", "item", "s1", "curated"),
            Insight("2026-07-08", "execution", 2, "new item", "item", "s2", "auto:github"),
        ],
        root=tmp_path,
    )

    df = load_insights(root=tmp_path, date="2026-07-08")

    assert sorted(df["title"].tolist()) == ["duplicate", "new item"]
    assert len(df) == 2


def test_concurrent_same_day_writers_do_not_drop_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two writers racing on one date should not collapse to one day-file update."""
    original_write_text = Path.write_text
    day_file_barrier = threading.Barrier(2)

    def write_text_with_day_file_race(
        path: Path, data: str, *args: object, **kwargs: object
    ) -> int:
        if path.name == "2026-07-08.json":
            day_file_barrier.wait(timeout=5)
        return original_write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", write_text_with_day_file_race)

    a = Insight("2026-07-08", "data_axis", 1, "writer a", "a", "sa", "curated")
    b = Insight("2026-07-08", "execution", 2, "writer b", "b", "sb", "curated")

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(save_insights, [insight], root=tmp_path) for insight in (a, b)]
        paths = [path for fut in futures for path in fut.result()]

    df = load_insights(root=tmp_path, date="2026-07-08")

    assert {p.parent.name for p in paths} == {"items"}
    assert sorted(df["title"].tolist()) == ["writer a", "writer b"]
