"""review-sync exit codes: default never blocks agents on open findings."""

from __future__ import annotations

from pathlib import Path

from quant.review.__main__ import main as review_main
from quant.review.sync import sync_pr


def test_sync_cli_exits_zero_even_with_open_findings(tmp_path: Path, monkeypatch) -> None:
    payload = {
        "number": 3,
        "reviews": [],
        "comments": [
            {
                "id": 1,
                "user": {"login": "cursor[bot]"},
                "path": "src/a.py",
                "line": 1,
                "position": 1,
                "body": "**Bugbot** real finding\n\n[Fix in Cursor](https://x)",
            }
        ],
        "issue_comments": [],
        "checks": [{"name": "Cursor Bugbot", "conclusion": "neutral"}],
    }

    def fake_sync(pr: int, **kwargs):  # type: ignore[no-untyped-def]
        return sync_pr(pr, payload=payload, inbox_root=tmp_path)

    monkeypatch.setattr("quant.review.__main__.sync_pr", fake_sync)
    assert review_main(["sync", "--pr", "3", "--json"]) == 0
    assert review_main(["sync", "--pr", "3", "--strict"]) == 1
