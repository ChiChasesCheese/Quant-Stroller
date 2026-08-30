"""Correctness proofs for the qs-zn6a / qs-63hw reconciliation diagnostic.

**Hermetic and synthetic throughout.** These tests never read the repository's real
verdicts or call ``bd``: they build a small fixture universe on ``tmp_path`` so the
classifier's behaviour is pinned by construction rather than by whatever the live record
happens to look like today. A test that asserted on live repo state would be red for a
reason outside this spike's control and would tell us nothing about the code.

The diagnostic itself reports only — it creates no ticket, mutates no ticket, and edits no
verdict — and there is a test for that too (every public entry point is read-only).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from research.scout_labs.verdict_recon.verdict_ticket_recon import (
    GHOST,
    LINKED,
    NEEDS_HUMAN,
    RECOVERED,
    REJECTED,
    RETIRED_MD,
    UNRECORDED,
    WOULD_BE_ACCEPT,
    classify_verdict,
    extract_ticket_ids,
    format_report,
    load_tickets,
    load_verdicts,
    reconcile,
)

# The exact shape the real field takes: an entire slab of bd stdout, banner included.
_BD_STDOUT = (
    "✓ Created issue: qs-yg7c — trend-following: spectral-mass 信号设计\n"
    "  Priority: P2\n  Status: open\n"
    "Install the beads plugin for automatic workflow context"
)


def _verdict(**kwargs: object) -> dict[str, object]:
    base: dict[str, object] = {
        "idea_id": "aaaa1111",
        "decision": "accept",
        "rationale": "",
        "priority": 2,
        "module": "risk",
        "title": "t",
        "reviewer": "agent",
        "reviewed_at": "2026-08-01",
        "ticket_id": "",
        "_path": "research/ideas/verdicts/aaaa1111.json",
    }
    base.update(kwargs)
    return base


# ------------------------------------------------------------------ id extraction


def test_extracts_the_id_from_a_slab_of_bd_stdout() -> None:
    """Defect 1 of qs-zn6a: the field holds stdout, not an id. Parse it anyway."""
    assert extract_ticket_ids(_BD_STDOUT) == ("qs-yg7c",)


def test_prefers_the_created_issue_form_over_a_bare_scan() -> None:
    """A title that itself mentions another ticket must not shadow the created id."""
    text = "✓ Created issue: qs-abc1 — follow-up to qs-zzz9\n  Status: open"
    assert extract_ticket_ids(text) == ("qs-abc1",)


def test_falls_back_to_a_bare_scan_and_deduplicates() -> None:
    assert extract_ticket_ids("see qs-abc1 and qs-abc1 and qs-de2f") == ("qs-abc1", "qs-de2f")


def test_extracts_sub_ticket_ids_with_a_dot() -> None:
    assert extract_ticket_ids("✓ Created issue: qs-e1nu.19 — probe") == ("qs-e1nu.19",)


def test_no_id_in_an_empty_or_placeholder_field() -> None:
    assert extract_ticket_ids("") == ()
    assert extract_ticket_ids("PENDING-BD") == ()
    assert extract_ticket_ids("research/backlog/risk.md") == ()


# ------------------------------------------------------------------ classification


def test_accept_pointing_at_a_live_ticket_is_linked() -> None:
    row = classify_verdict(_verdict(ticket_id=_BD_STDOUT), frozenset({"qs-yg7c"}), [])
    assert row.status == LINKED
    assert row.resolved_ids == ("qs-yg7c",)
    assert not row.is_broken_record


def test_accept_pointing_at_a_vanished_ticket_is_a_ghost() -> None:
    """The 'lost cloud workspace' failure: an id was recorded, the ticket never existed."""
    row = classify_verdict(_verdict(ticket_id=_BD_STDOUT), frozenset({"qs-other"}), [])
    assert row.status == GHOST
    assert row.is_broken_record


def test_accept_with_no_id_at_all_is_unrecorded() -> None:
    """The 'silent creation failure' mode — the one that looks exactly like success."""
    assert classify_verdict(_verdict(ticket_id=""), frozenset(), []).status == UNRECORDED
    assert classify_verdict(_verdict(ticket_id="PENDING-BD"), frozenset(), []).status == UNRECORDED


def test_accept_pointing_at_a_retired_markdown_backlog_is_flagged_separately() -> None:
    row = classify_verdict(_verdict(ticket_id="research/backlog/risk.md"), frozenset(), [])
    assert row.status == RETIRED_MD
    assert row.is_broken_record


def test_a_ticket_that_cites_the_verdict_marks_it_recovered_not_linked() -> None:
    """A recovery pass makes the work visible; the *record* is still broken. Say both."""
    tickets = [
        {"id": "qs-new1", "description": "来源:scout 判决 research/ideas/verdicts/aaaa1111.json"}
    ]
    row = classify_verdict(_verdict(ticket_id=""), frozenset({"qs-new1"}), tickets)
    assert row.status == RECOVERED
    assert row.covering_tickets == ("qs-new1",)
    assert row.is_broken_record  # not silently upgraded to LINKED


def test_a_live_recorded_id_wins_over_a_citing_ticket() -> None:
    tickets = [{"id": "qs-new1", "notes": "aaaa1111"}]
    row = classify_verdict(_verdict(ticket_id=_BD_STDOUT), frozenset({"qs-yg7c"}), tickets)
    assert row.status == LINKED


def test_covering_search_reads_notes_and_acceptance_criteria_too() -> None:
    tickets = [{"id": "qs-n2", "acceptance_criteria": "closes idea aaaa1111"}]
    assert classify_verdict(_verdict(), frozenset(), tickets).covering_tickets == ("qs-n2",)


def test_reject_verdicts_need_no_ticket() -> None:
    row = classify_verdict(_verdict(decision="reject", ticket_id=""), frozenset(), [])
    assert row.status == REJECTED
    assert not row.is_broken_record


@pytest.mark.parametrize(
    "rationale",
    [
        "[would-be accept p3/experiment] blocked on bd workspace",
        "本属 accept priority=1 module=strategy-research",
        "INTENDED VERDICT = accept p3 module=data",
        "需要 bd 工作区就绪的 session 读取本 verdict 并转为真实 accept 工单",
    ],
)
def test_holds_that_say_they_are_really_accepts_are_separated(rationale: str) -> None:
    """qs-63hw's distinction: infrastructure-blocked holds are not open questions."""
    row = classify_verdict(_verdict(decision="hold", rationale=rationale), frozenset(), [])
    assert row.status == WOULD_BE_ACCEPT


def test_a_genuine_open_question_stays_needs_human() -> None:
    row = classify_verdict(
        _verdict(decision="hold", rationale="需人工判断:是否值得开一个新策略类别方向"),
        frozenset(),
        [],
    )
    assert row.status == NEEDS_HUMAN


def test_an_unknown_decision_is_surfaced_not_swallowed() -> None:
    row = classify_verdict(_verdict(decision="maybe"), frozenset(), [])
    assert row.status == "UNKNOWN_DECISION:maybe"
    row = classify_verdict(_verdict(decision=""), frozenset(), [])
    assert row.status == "UNKNOWN_DECISION:<empty>"


# ------------------------------------------------------------------ end to end on a fixture


def _fixture_repo(tmp_path: Path) -> Path:
    verdicts = tmp_path / "research" / "ideas" / "verdicts"
    verdicts.mkdir(parents=True)
    (verdicts / "aaaa1111.json").write_text(
        json.dumps({"decision": "accept", "ticket_id": "✓ Created issue: qs-live"}), "utf-8"
    )
    (verdicts / "bbbb2222.json").write_text(
        json.dumps({"decision": "accept", "ticket_id": "✓ Created issue: qs-gone"}), "utf-8"
    )
    (verdicts / "cccc3333.json").write_text(
        json.dumps({"decision": "hold", "rationale": "需人工判断"}), "utf-8"
    )
    (verdicts / "dddd4444.json").write_text(
        json.dumps({"decision": "reject", "rationale": "crowded"}), "utf-8"
    )
    backlog = tmp_path / "research" / "backlog"
    backlog.mkdir(parents=True)
    backlog.joinpath("tickets.jsonl").write_text(
        json.dumps({"id": "qs-live", "description": "d"}) + "\n", "utf-8"
    )
    return tmp_path


def test_end_to_end_on_a_fixture_repo_without_bd(tmp_path: Path) -> None:
    repo = _fixture_repo(tmp_path)
    verdicts = load_verdicts(repo)
    assert [v["idea_id"] for v in verdicts] == ["aaaa1111", "bbbb2222", "cccc3333", "dddd4444"]

    tickets, source, mirror = load_tickets(repo, prefer_bd=False)
    assert "tickets.jsonl" in source and mirror is None

    report = reconcile(verdicts, tickets, ticket_source=source, mirror=mirror)
    assert report.counts() == {GHOST: 1, LINKED: 1, NEEDS_HUMAN: 1, REJECTED: 1}
    assert [r.idea_id for r in report.by_status(GHOST)] == ["bbbb2222"]

    text = format_report(report)
    assert "bbbb2222" in text
    assert "creates no ticket, mutates no ticket" in text


def test_mirror_drift_is_reported_when_both_sources_are_readable(tmp_path: Path) -> None:
    """The mirror is what the docs site renders; drift from bd is itself a finding."""
    repo = _fixture_repo(tmp_path)
    bd_tickets = [{"id": "qs-live"}, {"id": "qs-onlybd"}]
    mirror = [{"id": "qs-live"}, {"id": "qs-onlymirror"}]
    report = reconcile(load_verdicts(repo), bd_tickets, ticket_source="bd", mirror=mirror)
    assert report.bd_only == ["qs-onlybd"]
    assert report.mirror_only == ["qs-onlymirror"]
    assert "Mirror drift" in format_report(report)


def test_missing_verdict_directory_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no verdict directory"):
        load_verdicts(tmp_path)


def test_no_ticket_source_at_all_fails_loudly(tmp_path: Path) -> None:
    (tmp_path / "research" / "ideas" / "verdicts").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="neither bd nor"):
        load_tickets(tmp_path, prefer_bd=False)


def test_the_diagnostic_never_writes_anything(tmp_path: Path) -> None:
    """Read-only by construction: the fixture tree is byte-identical after a full run."""
    repo = _fixture_repo(tmp_path)
    before = {p: p.read_bytes() for p in sorted(repo.rglob("*")) if p.is_file()}
    tickets, source, mirror = load_tickets(repo, prefer_bd=False)
    format_report(reconcile(load_verdicts(repo), tickets, ticket_source=source, mirror=mirror))
    after = {p: p.read_bytes() for p in sorted(repo.rglob("*")) if p.is_file()}
    assert before == after
