"""PR review ingress — Bugbot / human / CI → ReviewFinding."""

from __future__ import annotations

from quant.review.ingest import parse_pr_activity
from quant.review.normalize import normalize_events


def _sample_payload() -> dict:
    return {
        "number": 42,
        "reviews": [
            {
                "id": 1001,
                "user": {"login": "alice"},
                "state": "CHANGES_REQUESTED",
                "body": "Please fix the null check in construct().",
                "submitted_at": "2026-07-16T10:00:00Z",
            }
        ],
        "comments": [
            {
                "id": 2001,
                "user": {"login": "cursor[bot]"},
                "path": "src/quant/foo/bar.py",
                "line": 17,
                "body": (
                    "**Bugbot** found a potential None dereference.\n\n"
                    "```suggestion\nif x is not None:\n    return x.value\n```\n"
                    "[Fix in Cursor](https://cursor.com/agents)"
                ),
                "created_at": "2026-07-16T10:01:00Z",
            },
            {
                "id": 2002,
                "user": {"login": "alice"},
                "path": "docs/guides/foo.md",
                "line": 3,
                "body": "This new module needs a link to the design doc.",
                "created_at": "2026-07-16T10:02:00Z",
            },
        ],
        "issue_comments": [
            {
                "id": 3001,
                "user": {"login": "bob"},
                "body": "Also update the changelog please.",
                "created_at": "2026-07-16T10:03:00Z",
            }
        ],
        "checks": [
            {
                "name": "Cursor Bugbot",
                "conclusion": "neutral",
                "html_url": "https://github.com/org/repo/runs/1",
            },
            {
                "name": "quality",
                "conclusion": "failure",
                "html_url": "https://github.com/org/repo/runs/2",
            },
        ],
    }


def test_parse_bugbot_inline_as_bugbot_source() -> None:
    events = parse_pr_activity(_sample_payload())
    bugbot = [e for e in events if e.source == "bugbot"]
    assert len(bugbot) == 1
    assert bugbot[0].path == "src/quant/foo/bar.py"
    assert bugbot[0].line == 17
    assert "None dereference" in bugbot[0].body


def test_parse_human_review_and_inline() -> None:
    events = parse_pr_activity(_sample_payload())
    human = [e for e in events if e.source == "human"]
    assert len(human) >= 2
    paths = {e.path for e in human if e.path}
    assert "docs/guides/foo.md" in paths


def test_parse_ci_failure_as_ci_source() -> None:
    events = parse_pr_activity(_sample_payload())
    ci = [e for e in events if e.source == "ci"]
    assert any(e.title == "quality" and "failure" in e.body for e in ci)
    # Bugbot check is attribution context, not a separate CI failure finding
    assert not any(e.title == "Cursor Bugbot" and e.source == "ci" for e in ci)


def test_normalize_assigns_severity_and_category() -> None:
    events = parse_pr_activity(_sample_payload())
    findings = normalize_events(events, pr=42)
    assert findings
    by_source = {f.source: f for f in findings}
    assert by_source["bugbot"].severity in {"blocker", "major"}
    assert by_source["bugbot"].category == "correctness"
    docs = [f for f in findings if f.path and f.path.startswith("docs/")]
    assert docs and docs[0].category == "docs"
    changelog = [f for f in findings if "changelog" in f.body.lower()]
    assert changelog and changelog[0].category == "changelog"


def test_normalize_idempotency_key_stable() -> None:
    events = parse_pr_activity(_sample_payload())
    a = normalize_events(events, pr=42)
    b = normalize_events(events, pr=42)
    assert [f.finding_id for f in a] == [f.finding_id for f in b]
    assert len({f.finding_id for f in a}) == len(a)
