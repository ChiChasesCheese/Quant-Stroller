"""End-to-end: fetch PR activity → normalize → inbox → plan."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from quant.review.gh import Fetcher, fetch_pr_activity
from quant.review.inbox import write_inbox
from quant.review.ingest import parse_pr_activity
from quant.review.models import ActionPlan, ReviewFinding
from quant.review.normalize import normalize_events
from quant.review.plan import plan_actions


def sync_pr(
    pr: int,
    *,
    repo: str | None = None,
    fetcher: Fetcher | None = None,
    inbox_root: Path | None = None,
    payload: dict[str, Any] | None = None,
) -> tuple[list[ReviewFinding], ActionPlan]:
    """Pull (or accept) PR activity, persist inbox, return findings + plan."""
    data = payload if payload is not None else fetch_pr_activity(pr, repo=repo, fetcher=fetcher)
    events = parse_pr_activity(data)
    findings = normalize_events(events, pr=pr)
    write_inbox(findings, root=inbox_root, pr=pr)
    plan = plan_actions(findings)
    return findings, plan
