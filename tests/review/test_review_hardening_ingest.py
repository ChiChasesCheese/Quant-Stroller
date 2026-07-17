"""Hedge-fund bar: ignore noise, outdated threads, and unbounded bodies."""

from __future__ import annotations

from quant.review.ingest import parse_pr_activity
from quant.review.models import ReviewFinding
from quant.review.plan import plan_actions


def test_skips_outdated_inline_comments() -> None:
    payload = {
        "number": 1,
        "reviews": [],
        "comments": [
            {
                "id": 1,
                "user": {"login": "cursor[bot]"},
                "path": "src/a.py",
                "line": None,
                "original_line": 10,
                "position": None,
                "body": "**Bugbot** stale finding on old line",
            },
            {
                "id": 2,
                "user": {"login": "cursor[bot]"},
                "path": "src/a.py",
                "line": 12,
                "position": 4,
                "body": "**Bugbot** live finding",
            },
        ],
        "issue_comments": [],
        "checks": [],
    }
    events = parse_pr_activity(payload)
    assert len(events) == 1
    assert "live finding" in events[0].body


def test_skips_ci_advisory_marker_comments() -> None:
    payload = {
        "number": 1,
        "reviews": [],
        "comments": [],
        "issue_comments": [
            {
                "id": 9,
                "user": {"login": "github-actions[bot]"},
                "body": "<!-- docs-sync-reminder -->\nPlease update docs.",
            },
            {
                "id": 10,
                "user": {"login": "alice"},
                "body": "Real review: fix the race in submit().",
            },
        ],
        "checks": [],
    }
    events = parse_pr_activity(payload)
    assert len(events) == 1
    assert "race" in events[0].body


def test_skips_fluff_lgtm_reviews() -> None:
    payload = {
        "number": 1,
        "reviews": [
            {"id": 1, "user": {"login": "bob"}, "state": "APPROVED", "body": "LGTM"},
            {
                "id": 2,
                "user": {"login": "carol"},
                "state": "CHANGES_REQUESTED",
                "body": "Please add a lookahead invariance test.",
            },
        ],
        "comments": [],
        "issue_comments": [],
        "checks": [],
    }
    events = parse_pr_activity(payload)
    assert len(events) == 1
    assert "lookahead" in events[0].body


def test_truncates_oversized_bodies() -> None:
    huge = "x" * 20_000
    payload = {
        "number": 1,
        "reviews": [],
        "comments": [
            {
                "id": 1,
                "user": {"login": "cursor[bot]"},
                "path": "src/a.py",
                "line": 1,
                "position": 1,
                "body": f"**Bugbot** overflow\n{huge}",
            }
        ],
        "issue_comments": [],
        "checks": [],
    }
    events = parse_pr_activity(payload)
    assert len(events[0].body) <= 4000 + 80  # soft cap + ellipsis marker
    assert events[0].body.endswith("…[truncated]")


def test_plan_caps_actionable_items_with_overflow_note() -> None:
    findings = [
        ReviewFinding(
            finding_id=f"id{i:02d}",
            pr=9,
            source="human",
            severity="major",
            category="correctness",
            title=f"issue {i}",
            body=f"body {i}",
            path="src/a.py",
            line=i,
            author="r",
        )
        for i in range(30)
    ]
    plan = plan_actions(findings, max_items=10)
    assert plan.open_count == 10
    assert plan.overflow_count == 20
    assert "20" in (plan.note or "")
