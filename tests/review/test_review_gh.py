"""GitHub fetch seam — injectable Fetcher (no network / no gh binary)."""

from __future__ import annotations

from typing import Any

from quant.review.gh import fetch_pr_activity


def test_fetch_pr_activity_empty_head_sha_and_coerces_non_lists() -> None:
    """Missing head.sha → empty checks; non-list collections coerce to []."""
    calls: list[str] = []

    def fetcher(path: str) -> Any:
        calls.append(path)
        if path.endswith("/pulls/9"):
            return {"head": {}}  # no sha
        if "/reviews" in path or "/comments" in path:
            return {"not": "a-list"}
        raise AssertionError(f"unexpected path: {path}")

    payload = fetch_pr_activity(9, repo="acme/quant", fetcher=fetcher)
    assert payload["number"] == 9
    assert payload["reviews"] == []
    assert payload["comments"] == []
    assert payload["issue_comments"] == []
    assert payload["checks"] == []
    assert not any("check-runs" in c for c in calls)
    assert any(c.endswith("/pulls/9") for c in calls)


def test_fetch_pr_activity_reads_check_runs_when_head_sha_present() -> None:
    def fetcher(path: str) -> Any:
        if path.endswith("/pulls/3"):
            return {"head": {"sha": "abc123"}}
        if "/reviews" in path or path.endswith("/comments?per_page=100"):
            return []
        if "/issues/3/comments" in path:
            return []
        if "check-runs" in path:
            return {
                "check_runs": [
                    {
                        "name": "quality",
                        "conclusion": "success",
                        "html_url": "https://example.test/1",
                    },
                    "ignore-non-dict",
                ]
            }
        raise AssertionError(path)

    payload = fetch_pr_activity(3, repo="acme/quant", fetcher=fetcher)
    assert payload["checks"] == [
        {
            "name": "quality",
            "conclusion": "success",
            "html_url": "https://example.test/1",
        }
    ]
