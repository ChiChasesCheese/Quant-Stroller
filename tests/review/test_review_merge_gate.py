"""Bugbot is advisory — merge depends on repo CI only, never on Bugbot quota."""

from __future__ import annotations

from quant.review.ingest import parse_pr_activity
from quant.review.merge import blocking_ci_failures, merge_allowed
from quant.review.normalize import normalize_events
from quant.review.plan import plan_actions


def test_drops_bugbot_usage_limit_infra_comments() -> None:
    payload = {
        "number": 256,
        "reviews": [],
        "comments": [],
        "issue_comments": [
            {
                "id": 1,
                "user": {"login": "cursor[bot]"},
                "body": (
                    "### Bugbot couldn't run - usage limit reached\n\n"
                    "Bugbot is counted against Cursor usage for this user or team, "
                    "and this run hit a usage or spend limit.\n"
                ),
            },
            {
                "id": 2,
                "user": {"login": "alice"},
                "body": "Please add a test for the null path.",
            },
        ],
        "checks": [
            {"name": "Cursor Bugbot", "conclusion": "neutral", "html_url": "https://x"},
            {"name": "lint · type · test", "conclusion": "success", "html_url": "https://y"},
        ],
    }
    events = parse_pr_activity(payload)
    assert not any("usage limit" in e.body.lower() for e in events)
    assert any("null path" in e.body for e in events)
    # Bugbot check must never become a CI finding
    assert not any(e.source == "ci" for e in events)


def test_merge_allowed_when_only_bugbot_check_is_unhappy() -> None:
    checks = [
        {"name": "Cursor Bugbot", "conclusion": "neutral"},
        {"name": "Cursor Bugbot Autofix", "conclusion": "neutral"},
        {"name": "lint · type · test", "conclusion": "success"},
        {"name": "docs build (strict)", "conclusion": "success"},
    ]
    assert merge_allowed(checks) is True
    assert blocking_ci_failures(checks) == []


def test_merge_blocked_only_by_repo_ci_failure() -> None:
    checks = [
        {"name": "Cursor Bugbot", "conclusion": "failure"},
        {"name": "lint · type · test", "conclusion": "failure"},
    ]
    assert merge_allowed(checks) is False
    failures = blocking_ci_failures(checks)
    assert len(failures) == 1
    assert failures[0]["name"] == "lint · type · test"


def test_bugbot_findings_do_not_block_merge_gate() -> None:
    """Real Bugbot findings stay in the plan (best-effort), but merge_allowed is CI-only."""
    payload = {
        "number": 1,
        "reviews": [],
        "comments": [
            {
                "id": 1,
                "user": {"login": "cursor[bot]"},
                "path": "src/a.py",
                "line": 3,
                "position": 1,
                "body": "**Bugbot** null deref\n\n[Fix in Cursor](https://cursor.com)",
            }
        ],
        "issue_comments": [],
        "checks": [
            {"name": "Cursor Bugbot", "conclusion": "neutral"},
            {"name": "lint · type · test", "conclusion": "success"},
        ],
    }
    findings = normalize_events(parse_pr_activity(payload), pr=1)
    plan = plan_actions(findings)
    assert plan.open_count == 1  # still actionable for agents who want to clear inbox
    assert merge_allowed(payload["checks"]) is True
