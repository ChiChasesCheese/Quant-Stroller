"""Spec for the scout idea-triage funnel (raw idea event log → verdict → bd/reject).

Design: ADR-0005. These tests are the contract: deterministic content-hash id (idempotent
harvest), immutable raw event log, triage-queue = raw minus verdicts (set difference),
accept→bd (using the priority the agent decided, not a hardcoded one), reject→verdict archive
only, no ticket, idempotent throughout. Zero network; bd is a mock injected via runner
(mirrors tests/scout/test_scout_backlog_ticket.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.scout.models import ArxivPaper, GitHubRepo, SocialPost, VideoItem
from quant.scout.triage import (
    RawIdea,
    Verdict,
    apply_verdict,
    load_verdicts,
    reconcile_md_fallbacks,
    record_raw_idea,
    record_verdict,
    triage_queue,
)


def _paper(
    arxiv_id: str = "2601.00001", title: str = "A momentum microstructure alpha"
) -> ArxivPaper:
    return ArxivPaper(
        arxiv_id=arxiv_id,
        title=title,
        summary="We study intraday order-flow imbalance as a predictor.",
        authors=("A. N. Other",),
        categories=("q-fin.TR",),
        published="2026-07-01",
        updated="2026-07-01",
        url=f"https://arxiv.org/abs/{arxiv_id}",
    )


# ── 1. content-hash id: idempotent harvest ──────────────────────────────────


def test_idea_id_is_deterministic_and_independent_of_harvest_time() -> None:
    a = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    b = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-20")  # different day
    assert a.idea_id == b.idea_id  # id keys off the paper, not when we saw it


def test_distinct_sources_and_keys_get_distinct_ids() -> None:
    p = RawIdea.from_arxiv(_paper("2601.00001"), harvested_at="2026-07-14")
    q = RawIdea.from_arxiv(_paper("2601.00002"), harvested_at="2026-07-14")
    repo = RawIdea.from_repo(
        GitHubRepo(
            full_name="acme/alpha",
            description="an alpha lib",
            url="https://github.com/acme/alpha",
            stars=10,
            pushed_at="2026-07-01",
            language="Python",
        ),
        harvested_at="2026-07-14",
    )
    assert len({p.idea_id, q.idea_id, repo.idea_id}) == 3


def test_normalizers_cover_video_and_social() -> None:
    v = RawIdea.from_video(
        VideoItem(
            video_id="vid123",
            title="Walk-forward optimization explained",
            url="https://youtu.be/vid123",
            channel="@QuantPy",
            channel_id="c1",
            duration_s=600,
            view_count=1000,
            description="a tutorial",
        ),
        harvested_at="2026-07-14",
    )
    s = RawIdea.from_social(
        SocialPost(
            platform="xhs",
            post_id="note42",
            url="http://xhslink.com/o/note42",
            title="因子笔记",
            text="记录一个横截面因子想法",
            author="quant小红",
        ),
        harvested_at="2026-07-14",
    )
    assert v.source == "video" and v.title.startswith("Walk-forward")
    assert s.source == "xhs" and "因子" in s.summary


# ── 2. raw event log: append-only, immutable ────────────────────────────────


def test_record_raw_idea_is_write_once_immutable(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    p1 = record_raw_idea(idea, root=tmp_path)
    assert p1.exists()
    first = p1.read_text()
    # Record again (even if harvested_at changed): no overwrite, no duplicate -- one idea,
    # one immutable file
    idea_later = RawIdea.from_arxiv(_paper(), harvested_at="2026-08-01")
    p2 = record_raw_idea(idea_later, root=tmp_path)
    assert p2 == p1
    assert p2.read_text() == first  # immutable
    assert len(list((tmp_path / "raw").glob("*.json"))) == 1


# ── 3. triage-queue = raw minus verdicts (set-difference projection) ────────


def test_triage_queue_excludes_ideas_that_have_a_verdict(tmp_path: Path) -> None:
    i1 = RawIdea.from_arxiv(_paper("2601.00001"), harvested_at="2026-07-14")
    i2 = RawIdea.from_arxiv(_paper("2601.00002"), harvested_at="2026-07-14")
    record_raw_idea(i1, root=tmp_path)
    record_raw_idea(i2, root=tmp_path)
    assert {q["idea_id"] for q in triage_queue(root=tmp_path)} == {i1.idea_id, i2.idea_id}

    apply_verdict(
        Verdict(idea_id=i1.idea_id, decision="reject", rationale="纯理论、无数据接入路径"),
        root=tmp_path,
        runner=lambda args: "",  # never called for reject, but keep it injected
    )
    remaining = triage_queue(root=tmp_path)
    assert [q["idea_id"] for q in remaining] == [i2.idea_id]  # i1 already judged, dequeued


# ── 4. accept → bd ticket, uses the agent-decided priority (not a hardcoded 2) ─


def test_accept_files_bd_ticket_with_agent_priority(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(args)
        if args[:1] == ["list"]:
            return "[]"
        return "qs-new1"

    ticket = apply_verdict(
        Verdict(
            idea_id=idea.idea_id,
            decision="accept",
            priority=1,
            module="strategy-research",
            title="Test intraday OFI alpha on US",
            rationale="有数据(1m intraday 已接),机制可信,值得进队列",
        ),
        root=tmp_path,
        runner=runner,
    )
    assert ticket == "qs-new1"
    create = next(c for c in calls if c[:1] == ["create"])
    # priority comes from the verdict (1), not file_ticket's hardcoded 2
    assert "-p" in create and create[create.index("-p") + 1] == "1"
    # idea_id hangs on the ticket as external-ref, traceable back to the raw event
    assert "--external-ref" in create and create[create.index("--external-ref") + 1] == idea.idea_id
    # triage is aligned with file_ticket: must carry origin:scout
    assert "origin:scout" in " ".join(create)


def test_apply_verdict_is_idempotent(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    create_calls = 0

    def runner(args: list[str]) -> str:
        nonlocal create_calls
        if args[:1] == ["list"]:
            return "[]"
        create_calls += 1
        return "qs-new1"

    v = Verdict(
        idea_id=idea.idea_id,
        decision="accept",
        priority=2,
        module="strategy-research",
        title="Test idempotent",
        rationale="x",
    )
    first = apply_verdict(v, root=tmp_path, runner=runner)
    second = apply_verdict(v, root=tmp_path, runner=runner)  # rerun
    assert first == second == "qs-new1"
    assert create_calls == 1  # ticket created only once


# ── 5. reject → verdict archive only, no ticket ─────────────────────────────


def test_reject_records_verdict_but_files_no_ticket(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    calls: list[list[str]] = []

    apply_verdict(
        Verdict(
            idea_id=idea.idea_id,
            decision="reject",
            rationale="公式空间、无正交证据源,记分板已饱和",
        ),
        root=tmp_path,
        runner=lambda args: calls.append(args) or "",
    )
    assert calls == []  # never touches bd
    verdicts = load_verdicts(root=tmp_path)
    assert verdicts[idea.idea_id]["decision"] == "reject"  # auditable: seen, said no, why
    assert "饱和" in verdicts[idea.idea_id]["rationale"]


# ── 6. the six-bucket heuristic is demoted to a hint, no longer the decision ─


def test_heuristic_bucket_is_carried_as_hint(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(title="An intraday microstructure execution study"))
    # bucket exists and is a string hint (the actual archive is the agent verdict, not keywords)
    assert isinstance(idea.bucket, str) and idea.bucket
    p = record_raw_idea(idea, root=tmp_path)
    stored = json.loads(p.read_text())
    assert stored["bucket"] == idea.bucket


# ── 7. hardened contract: never silently swallow a ticket ───────────────────


def test_typo_decision_fails_loud_not_silently_archived(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    # A misspelled decision treated as "not accept" and silently archived would quietly drop
    # an idea that should be ticketed -- must fail loud
    with pytest.raises(ValueError, match="unknown decision"):
        apply_verdict(
            Verdict(idea_id=idea.idea_id, decision="acccept", rationale="typo"),
            root=tmp_path,
            runner=lambda args: "qs-x",
        )
    assert load_verdicts(root=tmp_path) == {}  # no half-baked archive left behind


def test_accept_without_title_is_rejected(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    with pytest.raises(ValueError, match="non-empty title"):
        apply_verdict(
            Verdict(
                idea_id=idea.idea_id,
                decision="accept",
                priority=1,
                module="strategy-research",
                title="   ",
                rationale="有数据",
            ),
            root=tmp_path,
            runner=lambda args: "[]" if args[:1] == ["list"] else "qs-x",
        )


def test_accept_without_priority_is_rejected(tmp_path: Path) -> None:
    """accept must carry a priority -- if missing, fail loud; do not silently file an
    unprioritized ticket."""
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    with pytest.raises(ValueError, match="priority"):
        apply_verdict(
            Verdict(
                idea_id=idea.idea_id,
                decision="accept",
                priority=None,
                module="strategy-research",
                title="Need a priority",
                rationale="有数据",
            ),
            root=tmp_path,
            runner=lambda args: "[]" if args[:1] == ["list"] else "qs-x",
        )
    assert load_verdicts(root=tmp_path) == {}


# ── 8. md fallback reconcile → bd ticket, verdict stays write-once ──────────


def test_reconcile_md_fallback_creates_bd_ticket_and_sidecar(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper(), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    md_ticket = str(tmp_path / "backlog" / "strategy-research.md")
    record_verdict(
        Verdict(
            idea_id=idea.idea_id,
            decision="accept",
            priority=1,
            module="strategy-research",
            title="Backfill md fallback",
            rationale="有数据,值得回灌 bd",
            reviewed_at="2026-07-17",
            ticket_id=md_ticket,
        ),
        root=tmp_path,
    )
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(args)
        if args[:1] == ["list"]:
            return "[]"
        return "qs-re1"

    mappings = reconcile_md_fallbacks(root=tmp_path, runner=runner)

    assert mappings == [
        {
            "idea_id": idea.idea_id,
            "md_ticket_id": md_ticket,
            "bd_ticket_id": "qs-re1",
            "title": "Backfill md fallback",
            "module": "strategy-research",
            "priority": 1,
            "external_ref": f"idea:{idea.idea_id}",
        }
    ]
    create = next(c for c in calls if c[:1] == ["create"])
    assert "-p" in create and create[create.index("-p") + 1] == "1"
    joined = " ".join(create)
    assert "module:strategy-research" in joined and "type:research" in joined
    assert "origin:scout" in joined
    assert "--external-ref" in create
    assert create[create.index("--external-ref") + 1] == f"idea:{idea.idea_id}"
    assert (tmp_path / "reconcile" / f"{idea.idea_id}.json").exists()
    assert load_verdicts(root=tmp_path)[idea.idea_id]["ticket_id"] == md_ticket

    reconcile_md_fallbacks(root=tmp_path, runner=runner)
    assert [c[0] for c in calls].count("create") == 1


def test_reconcile_md_fallback_reuses_existing_bd_by_title(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper("2601.00003"), harvested_at="2026-07-14")
    title = "Existing bd title"
    record_verdict(
        Verdict(
            idea_id=idea.idea_id,
            decision="accept",
            priority=2,
            module="data",
            title=title,
            rationale="已落 md,但 bd 里同名票存在",
            ticket_id=str(tmp_path / "backlog" / "data.md"),
        ),
        root=tmp_path,
    )

    def runner(args: list[str]) -> str:
        if args[:1] == ["list"]:
            return f'[{{"id": "qs-existing", "title": "{title}"}}]'
        raise AssertionError("must not create again when a same-name bd ticket exists")

    mappings = reconcile_md_fallbacks(root=tmp_path, runner=runner)

    assert mappings[0]["bd_ticket_id"] == "qs-existing"
    sidecar = json.loads((tmp_path / "reconcile" / f"{idea.idea_id}.json").read_text())
    assert sidecar["bd_ticket_id"] == "qs-existing"


def test_reconcile_skips_accepts_that_already_have_qs_ticket_ids(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(_paper("2601.00004"), harvested_at="2026-07-14")
    record_verdict(
        Verdict(
            idea_id=idea.idea_id,
            decision="accept",
            priority=1,
            module="strategy-research",
            title="Already real bd",
            rationale="已是真 beads 票",
            ticket_id="qs-real1",
        ),
        root=tmp_path,
    )

    def runner(args: list[str]) -> str:
        raise AssertionError(f"already-qs verdict should not touch bd: {args}")

    assert reconcile_md_fallbacks(root=tmp_path, runner=runner) == []
    assert not (tmp_path / "reconcile").exists()


def _record_md_fallback_accept(root: Path, idea_id: str, *, title: str) -> None:
    record_verdict(
        Verdict(
            idea_id=idea_id,
            decision="accept",
            priority=1,
            module="strategy-research",
            title=title,
            rationale="md 兜底待迁",
            reviewed_at="2026-07-17",
            ticket_id=str(root / "backlog" / "strategy-research.md"),
        ),
        root=root,
    )


def test_reconcile_tolerates_corrupt_sidecar_and_repairs_it(tmp_path: Path) -> None:
    """A half-written sidecar must not wedge reconcile forever -- treat it as absent, recompute
    and atomically rewrite (self-heal)."""
    idea = RawIdea.from_arxiv(_paper("2601.00005"), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    _record_md_fallback_accept(tmp_path, idea.idea_id, title="Heal corrupt sidecar")
    sidecar = tmp_path / "reconcile" / f"{idea.idea_id}.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text('{"idea_id": "trunc')  # truncated JSON left by a crash

    def runner(args: list[str]) -> str:
        if args[:1] == ["list"]:
            return "[]"
        return "qs-heal1"

    mappings = reconcile_md_fallbacks(root=tmp_path, runner=runner)  # must not raise

    assert mappings[0]["bd_ticket_id"] == "qs-heal1"
    assert json.loads(sidecar.read_text())["bd_ticket_id"] == "qs-heal1"  # rewritten and repaired


def test_reconcile_sidecar_stays_write_once(tmp_path: Path) -> None:
    """An intact existing sidecar stays write-once: returned as is, not rewritten, no duplicate
    ticket."""
    idea = RawIdea.from_arxiv(_paper("2601.00006"), harvested_at="2026-07-14")
    record_raw_idea(idea, root=tmp_path)
    _record_md_fallback_accept(tmp_path, idea.idea_id, title="Keep existing sidecar")
    sidecar = tmp_path / "reconcile" / f"{idea.idea_id}.json"
    sidecar.parent.mkdir(parents=True)
    seeded = {"idea_id": idea.idea_id, "bd_ticket_id": "qs-prev"}
    sidecar.write_text(json.dumps(seeded))
    before = sidecar.read_text()

    def runner(args: list[str]) -> str:
        if args[:1] == ["list"]:
            return "[]"
        raise AssertionError("must not create again when the sidecar already exists")

    assert reconcile_md_fallbacks(root=tmp_path, runner=runner) == [seeded]
    assert sidecar.read_text() == before
