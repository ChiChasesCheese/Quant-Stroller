"""GitHub fetch seam — production uses ``gh api``; tests inject a Fetcher."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from typing import Any

Fetcher = Callable[[str], Any]


def _gh_api(path: str) -> Any:
    proc = subprocess.run(
        ["gh", "api", path],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def fetch_pr_activity(
    pr: int,
    *,
    repo: str | None = None,
    fetcher: Fetcher | None = None,
) -> dict[str, Any]:
    """Assemble the activity payload consumed by :func:`parse_pr_activity`.

    ``repo`` is ``owner/name``. When omitted, uses ``gh`` placeholders
    ``{owner}/{repo}`` which the CLI substitutes from the local git remote.
    """
    fetch = fetcher or _gh_api
    owner_repo = repo or "{owner}/{repo}"
    base = f"repos/{owner_repo}/pulls/{pr}"
    # per_page=100: one page covers typical prop-shop PRs; agents re-sync after fixes.
    page = "per_page=100"
    pr_data = fetch(base)
    head_sha = str(pr_data.get("head", {}).get("sha") or "")
    reviews = fetch(f"{base}/reviews?{page}")
    comments = fetch(f"{base}/comments?{page}")
    issue_comments = fetch(f"repos/{owner_repo}/issues/{pr}/comments?{page}")
    if head_sha:
        checks_raw = fetch(f"repos/{owner_repo}/commits/{head_sha}/check-runs?{page}")
    else:
        checks_raw = {"check_runs": []}

    checks = (checks_raw.get("check_runs") or []) if isinstance(checks_raw, dict) else checks_raw

    return {
        "number": pr,
        "reviews": reviews if isinstance(reviews, list) else [],
        "comments": comments if isinstance(comments, list) else [],
        "issue_comments": issue_comments if isinstance(issue_comments, list) else [],
        "checks": [
            {
                "name": c.get("name"),
                "conclusion": c.get("conclusion"),
                "html_url": c.get("html_url"),
            }
            for c in checks
            if isinstance(c, dict)
        ],
    }
