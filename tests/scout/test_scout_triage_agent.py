"""Spec for scheduled triage agent: queue → rubric → apply (qs-1yp.5 / G2.3).

Hermetic: tmp idea root + injected bd runner. Covers actor naming, reject paper trail,
and batch consumption of triage-queue.
"""

from __future__ import annotations

from pathlib import Path

from quant.scout.agent import run_triage_agent, score_to_verdict
from quant.scout.models import ArxivPaper
from quant.scout.rubric import RubricContext, RubricScore, score_idea
from quant.scout.triage import RawIdea, _triage_actor, load_verdicts, record_raw_idea, triage_queue


def _paper(arxiv_id: str, title: str) -> ArxivPaper:
    return ArxivPaper(
        arxiv_id=arxiv_id,
        title=title,
        summary="microcap capacity niche for propshop",
        authors=("A. N. Other",),
        categories=("q-fin.TR",),
        published="2026-07-01",
        updated="2026-07-01",
        url=f"https://arxiv.org/abs/{arxiv_id}",
    )


def test_triage_actor_is_scout_triage_reviewer() -> None:
    from quant.scout.triage import Verdict

    v = Verdict(idea_id="x", decision="reject", rationale="n/a", reviewer="rubric")
    assert _triage_actor(v) == "scout-triage:rubric"
    v2 = Verdict(idea_id="x", decision="accept", rationale="n/a", reviewer="nightly")
    assert _triage_actor(v2) == "scout-triage:nightly"


def test_run_triage_agent_consumes_queue_reject_leaves_trace(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(
        _paper("2601.00010", "Yet another momentum factor transform"),
        harvested_at="2026-07-19",
    )
    # Force formula_space so rubric rejects deterministically.
    from dataclasses import replace

    idea = replace(idea, bucket="formula_space")
    record_raw_idea(idea, root=tmp_path)
    assert len(triage_queue(root=tmp_path)) == 1

    batch = run_triage_agent(
        root=tmp_path,
        reviewer="rubric",
        runner=lambda args: (_ for _ in ()).throw(
            AssertionError(f"reject must not call bd: {args}")
        ),
        reviewed_at="2026-07-19",
    )
    assert batch.n_queued == 1
    assert batch.n_applied == 1
    assert batch.n_reject == 1
    assert batch.n_accept == 0
    assert triage_queue(root=tmp_path) == []  # out of queue
    verdicts = load_verdicts(root=tmp_path)
    assert verdicts[idea.idea_id]["decision"] == "reject"
    assert verdicts[idea.idea_id]["reviewer"] == "rubric"
    assert verdicts[idea.idea_id]["rationale"]  # paper trail: looked at, said no, and why


def test_run_triage_agent_accept_files_bd_with_priority(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(
        _paper("2601.00011", "Microcap illiquidity niche sleeve"),
        harvested_at="2026-07-19",
    )
    from dataclasses import replace

    idea = replace(idea, bucket="capacity_niche")
    record_raw_idea(idea, root=tmp_path)
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(args)
        if args[:1] == ["list"]:
            return "[]"
        return "qs-triage1"

    batch = run_triage_agent(
        root=tmp_path,
        reviewer="nightly",
        runner=runner,
        reviewed_at="2026-07-19",
    )
    assert batch.n_accept == 1
    assert batch.results[0]["ticket_id"] == "qs-triage1"
    create = next(c for c in calls if c[:1] == ["create"])
    assert "-p" in create and create[create.index("-p") + 1] == "1"
    # verdict reviewer lands for actor scout-triage:nightly on real bd path
    assert load_verdicts(root=tmp_path)[idea.idea_id]["reviewer"] == "nightly"


def test_score_to_verdict_preserves_reviewer() -> None:
    idea = {"idea_id": "abc", "title": "x"}
    score = RubricScore(decision="hold", rationale="unclear", checks={})
    v = score_to_verdict(idea, score, reviewer="rubric", reviewed_at="2026-07-19")
    assert v.reviewer == "rubric"
    assert v.decision == "hold"
    assert _triage_actor(v) == "scout-triage:rubric"


def test_bd_dup_context_blocks_accept(tmp_path: Path) -> None:
    idea = RawIdea.from_arxiv(
        _paper("2601.00012", "Capacity: Microcap illiquidity niche sleeve"),
        harvested_at="2026-07-19",
    )
    from dataclasses import replace

    # Title after rubric prefixing will be "Capacity: Microcap..." — seed open titles
    # with the raw title to exercise ctx.open_ticket_titles on the raw idea title.
    idea = replace(idea, bucket="capacity_niche", title="Dup title exact")
    record_raw_idea(idea, root=tmp_path)
    batch = run_triage_agent(
        root=tmp_path,
        ctx=RubricContext(open_ticket_titles=frozenset({"Dup title exact"})),
        runner=lambda args: (_ for _ in ()).throw(AssertionError("bd_dup must not create")),
        reviewed_at="2026-07-19",
    )
    assert batch.n_reject == 1
    assert load_verdicts(root=tmp_path)[idea.idea_id]["decision"] == "reject"


def test_rubric_score_idea_exported_for_agent() -> None:
    # smoke: agent module + rubric share the same default judge contract
    s = score_idea(
        {
            "idea_id": "z",
            "title": "PIT filings panel",
            "summary": "new data axis",
            "bucket": "data_axis",
            "source": "arxiv",
        },
        ctx=RubricContext(),
    )
    assert s.decision == "accept" and s.module == "data"
