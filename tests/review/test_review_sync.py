"""sync_pr end-to-end with injected payload (no network)."""

from __future__ import annotations

from pathlib import Path

from quant.review.sync import sync_pr


def test_sync_pr_writes_inbox_and_plan(tmp_path: Path) -> None:
    payload = {
        "number": 7,
        "reviews": [],
        "comments": [
            {
                "id": 1,
                "user": {"login": "cursor[bot]"},
                "path": "src/quant/foo.py",
                "line": 3,
                "body": "**Bugbot** null deref\n\n[Fix in Cursor](https://cursor.com)",
                "created_at": "2026-07-16T00:00:00Z",
            }
        ],
        "issue_comments": [],
        "checks": [{"name": "Cursor Bugbot", "conclusion": "neutral", "html_url": ""}],
    }
    findings, plan = sync_pr(7, payload=payload, inbox_root=tmp_path)
    assert len(findings) == 1
    assert plan.open_count == 1
    assert (tmp_path / "pr-7.jsonl").exists()
