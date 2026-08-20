"""File review findings as beads tickets for cross-platform agent pickup.

Mirrors ``quant.scout.backlog.file_ticket``: injectable ``Runner``, idempotent
by title / external-ref. Uses ``quant.core.bd_cli`` (stdlib-only, shared with
``quant.scout`` — qs-6yyk.4 deleted the near-duplicate ``quant.review.bd_cli``)
so review stays decoupled from the rest of ``quant.*`` beyond that one shared
seam. Default runner stamps ``--actor review-coord``.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from quant.core.bd_cli import bd_executable, run_bd
from quant.review.models import ReviewFinding

Runner = Callable[[list[str]], str]

_MODULE_DEFAULT = "web"
DEFAULT_REVIEW_ACTOR = "review-coord"


def _ticket_title(finding: ReviewFinding) -> str:
    return f"review pr#{finding.pr}: {finding.title} ({finding.finding_id})"


def default_review_runner(args: list[str]) -> str:
    """bd runner with stable ``review-coord`` actor (env overrides)."""
    return run_bd(args, actor=DEFAULT_REVIEW_ACTOR)


def file_findings(
    findings: list[ReviewFinding],
    *,
    runner: Runner | None = None,
    module: str = _MODULE_DEFAULT,
) -> list[str]:
    """Create one bd ticket per non-nit finding; return ticket ids (existing or new)."""
    if runner is None:
        if bd_executable() is None:
            raise RuntimeError(
                "bd is not available; install beads and retry "
                "(open work SoT is beads only — research/backlog/*.md is retired)"
            )
        runner = default_review_runner
    existing = json.loads(runner(["list", "--json"]) or "[]")
    by_title = {str(r.get("title", "")): str(r.get("id", "")) for r in existing}
    ids: list[str] = []
    for finding in findings:
        if finding.severity == "nit":
            continue
        title = _ticket_title(finding)
        existing_id = by_title.get(title) or ""
        if existing_id:
            ids.append(existing_id)
            continue
        ext = f"review:pr-{finding.pr}:{finding.finding_id}"
        desc = (
            f"{finding.body}\n\n"
            f"source={finding.source} severity={finding.severity} "
            f"category={finding.category}\n"
            f"path={finding.path or '-'} line={finding.line or '-'}\n"
            f"author={finding.author}"
        )
        tid = runner(
            [
                "create",
                title,
                "-p",
                "1" if finding.severity == "blocker" else "2",
                "-d",
                desc,
                "-l",
                f"module:{module},type:eng,origin:review",
                "--external-ref",
                ext,
            ]
        )
        by_title[title] = tid
        ids.append(tid)
    return ids
