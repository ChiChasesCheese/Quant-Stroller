"""Cloud Review Loop -- entry point that feeds PR reviews back to any coding agent.

Cursor Bugbot / human reviews / CI failures are pulled via GitHub -> structured inbox ->
executable ActionPlan.
A local rubric enforces, for **new modules**, a design doc, tests, a doc link chain,
changelog/site sync, and low coupling / high cohesion.
Module discipline is the same as ``quant.docsgov``: stdlib-only, no import of other
``quant.*``.
"""

from __future__ import annotations

from quant.review.inbox import load_inbox, write_inbox
from quant.review.ingest import parse_pr_activity
from quant.review.merge import blocking_ci_failures, merge_allowed
from quant.review.models import ActionItem, ActionPlan, ReviewEvent, ReviewFinding
from quant.review.normalize import normalize_events
from quant.review.plan import plan_actions
from quant.review.rubric import check_rubric
from quant.review.sync import sync_pr

__all__ = [
    "ActionItem",
    "ActionPlan",
    "ReviewEvent",
    "ReviewFinding",
    "blocking_ci_failures",
    "check_rubric",
    "load_inbox",
    "merge_allowed",
    "normalize_events",
    "parse_pr_activity",
    "plan_actions",
    "sync_pr",
    "write_inbox",
]
