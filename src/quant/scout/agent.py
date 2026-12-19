"""Scheduled scout triage agent: triage-queue → rubric → apply_verdict.

G2.3 / qs-1yp.5. Consumes the ADR-0005 projection (:func:`triage_queue`), scores
each idea with the deterministic :func:`~quant.scout.rubric.score_idea` (or an
injected judge), and lands verdicts via :func:`~quant.scout.triage.apply_verdict`.

Actor attribution stays ``scout-triage:<reviewer>`` (see
:func:`quant.scout.triage._triage_actor` / ``BEADS_ACTOR`` override).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from quant.scout.backlog import Runner
from quant.scout.rubric import RubricContext, RubricScore, score_idea
from quant.scout.triage import Verdict, apply_verdict, triage_queue

Judge = Callable[[dict[str, Any]], RubricScore]


@dataclass(frozen=True, slots=True)
class TriageBatchResult:
    """One scheduled pass over the triage queue."""

    n_queued: int
    n_applied: int
    n_accept: int
    n_reject: int
    n_hold: int
    reviewer: str
    results: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_queued": self.n_queued,
            "n_applied": self.n_applied,
            "n_accept": self.n_accept,
            "n_reject": self.n_reject,
            "n_hold": self.n_hold,
            "reviewer": self.reviewer,
            "results": list(self.results),
        }


def _default_reviewed_at() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%d")


def score_to_verdict(
    idea: dict[str, Any],
    score: RubricScore,
    *,
    reviewer: str,
    reviewed_at: str,
) -> Verdict:
    """Map a :class:`RubricScore` onto a write-once :class:`Verdict`."""
    return Verdict(
        idea_id=str(idea["idea_id"]),
        decision=score.decision,
        rationale=score.rationale,
        priority=score.priority,
        module=score.module,
        title=score.title,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
    )


def run_triage_agent(
    *,
    root: Path | None = None,
    reviewer: str = "rubric",
    ctx: RubricContext | None = None,
    judge: Judge | None = None,
    runner: Runner | None = None,
    limit: int | None = None,
    reviewed_at: str | None = None,
) -> TriageBatchResult:
    """Consume ``triage_queue`` → score → ``apply_verdict`` (rejections leave an audit trail).

    Args:
        root: idea-funnel root (default ``research/ideas``).
        reviewer: lands in verdict + actor ``scout-triage:<reviewer>``.
        ctx: rubric world-state (open titles / saturated families).
        judge: optional override; default is :func:`score_idea`.
        runner: injected ``bd`` runner (tests); ``None`` → real bd + actor.
        limit: max ideas to process this pass (``None`` = all).
        reviewed_at: ISO date stamp; default today UTC.
    """
    when = reviewed_at or _default_reviewed_at()
    rubric_ctx = ctx or RubricContext()
    scorer: Judge = judge or (lambda idea: score_idea(idea, ctx=rubric_ctx))

    queue = triage_queue(root=root)
    if limit is not None:
        queue = queue[: max(0, limit)]

    results: list[dict[str, Any]] = []
    n_accept = n_reject = n_hold = 0
    for idea in queue:
        score = scorer(idea)
        verdict = score_to_verdict(idea, score, reviewer=reviewer, reviewed_at=when)
        ticket_id = apply_verdict(verdict, root=root, runner=runner)
        if score.decision == "accept":
            n_accept += 1
        elif score.decision == "reject":
            n_reject += 1
        else:
            n_hold += 1
        row = {
            "idea_id": str(idea["idea_id"]),
            "decision": score.decision,
            "ticket_id": ticket_id,
            "rationale": score.rationale,
            "checks": dict(score.checks),
        }
        results.append(row)
        logger.info(
            "triage-agent[{}]: {} → {} ticket={}",
            reviewer,
            idea.get("idea_id"),
            score.decision,
            ticket_id or "-",
        )

    return TriageBatchResult(
        n_queued=len(queue),
        n_applied=len(results),
        n_accept=n_accept,
        n_reject=n_reject,
        n_hold=n_hold,
        reviewer=reviewer,
        results=results,
    )
