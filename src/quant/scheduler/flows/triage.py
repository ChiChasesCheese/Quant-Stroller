"""Prefect scout-triage flow: cron/Prefect consumes triage-queue → verdict → apply.

``uv run python -m quant.scheduler.flows.triage`` or Prefect deployment
``scout-triage``. Actor defaults to ``scout-triage:<reviewer>`` via triage rails.

Callables (``runner`` / ``ctx``) stay on :func:`evaluate_triage_pass` for hermetic
tests — Prefect flow parameters must stay JSON-serializable.
"""

from __future__ import annotations

from pathlib import Path

from loguru import logger
from prefect import flow, task

from quant.scheduler.flows.daily import (
    DEFAULT_ALERT_PATH,
    RoutineResult,
    publish_routine_alerts,
)
from quant.scout.agent import TriageBatchResult, run_triage_agent
from quant.scout.backlog import Runner
from quant.scout.rubric import RubricContext


def evaluate_triage_pass(
    *,
    root: Path | str | None = None,
    reviewer: str = "rubric",
    ctx: RubricContext | None = None,
    runner: Runner | None = None,
    limit: int | None = None,
    reviewed_at: str | None = None,
) -> RoutineResult:
    """Run one triage-agent pass and map to a :class:`RoutineResult` for notify."""
    root_path = Path(root) if root is not None else None
    try:
        batch: TriageBatchResult = run_triage_agent(
            root=root_path,
            reviewer=reviewer,
            ctx=ctx,
            runner=runner,
            limit=limit,
            reviewed_at=reviewed_at,
        )
    except Exception as exc:  # patrol must never kill the host process
        return RoutineResult(
            name="scout-triage",
            ok=False,
            n_output=0,
            detail=f"{type(exc).__name__}: {exc}",
            data={"reviewer": reviewer},
        )
    detail = (
        f"queued={batch.n_queued} applied={batch.n_applied} "
        f"accept={batch.n_accept} reject={batch.n_reject} hold={batch.n_hold} "
        f"reviewer={batch.reviewer}"
    )
    return RoutineResult(
        name="scout-triage",
        ok=True,
        n_output=batch.n_applied,
        detail=detail,
        data=batch.to_dict(),
    )


@task
def run_scout_triage(
    root: str | None = None,
    reviewer: str = "rubric",
    limit: int | None = None,
    reviewed_at: str | None = None,
) -> RoutineResult:
    return evaluate_triage_pass(
        root=root,
        reviewer=reviewer,
        limit=limit,
        reviewed_at=reviewed_at,
    )


@flow(name="scout-triage")
def triage_flow(
    root: str | None = None,
    *,
    reviewer: str = "rubric",
    limit: int | None = None,
    reviewed_at: str | None = None,
    alert_path: str = str(DEFAULT_ALERT_PATH),
    webhook_url: str | None = None,
) -> dict[str, object]:
    """Cron/Prefect entry: queue → rubric → apply; publish routine heartbeat.

    Returns the batch ``to_dict()`` (JSON-friendly) for deployment observability.
    """
    batch = run_triage_agent(
        root=Path(root) if root else None,
        reviewer=reviewer,
        limit=limit,
        reviewed_at=reviewed_at,
    )
    routine = RoutineResult(
        name="scout-triage",
        ok=True,
        n_output=batch.n_applied,
        detail=(
            f"queued={batch.n_queued} accept={batch.n_accept} "
            f"reject={batch.n_reject} hold={batch.n_hold}"
        ),
        data=batch.to_dict(),
    )
    publish_routine_alerts([routine], alert_path=alert_path, webhook_url=webhook_url)
    logger.info("scout-triage done: {}", routine.detail)
    return batch.to_dict()


if __name__ == "__main__":
    triage_flow()
