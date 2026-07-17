"""File review findings as beads tickets for cross-platform agent pickup.

Mirrors ``quant.scout.backlog.file_ticket``: injectable ``Runner``, idempotent
by title / external-ref. Does **not** import scout (keeps review decoupled).
"""

from __future__ import annotations

import json
from collections.abc import Callable

from quant.review.models import ReviewFinding

Runner = Callable[[list[str]], str]

_MODULE_DEFAULT = "web"


def _ticket_title(finding: ReviewFinding) -> str:
    return f"review pr#{finding.pr}: {finding.title} ({finding.finding_id})"


def file_findings(
    findings: list[ReviewFinding],
    *,
    runner: Runner,
    module: str = _MODULE_DEFAULT,
) -> list[str]:
    """Create one bd ticket per non-nit finding; return ticket ids (existing or new)."""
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
