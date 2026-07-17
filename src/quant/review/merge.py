"""Merge gate — repo CI only; Cursor Bugbot is never merge-blocking.

Bugbot is usage-billed and can go dark (spend/usage limit, on-demand off).
A robust agent loop must still squash-merge when *our* GitHub Actions are green.
"""

from __future__ import annotations

from typing import Any

from quant.review.ingest import is_bugbot

_FAILED = frozenset({"failure", "timed_out", "cancelled"})


def blocking_ci_failures(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return failed checks that agents must clear before merge.

    Explicitly excludes any Cursor Bugbot / Bugbot Autofix check — those are
    advisory enrichment, never a merge requirement.
    """
    out: list[dict[str, Any]] = []
    for row in checks:
        name = str(row.get("name") or "")
        conclusion = str(row.get("conclusion") or "")
        if is_bugbot(check_name=name):
            continue
        if conclusion in _FAILED:
            out.append({"name": name, "conclusion": conclusion, "html_url": row.get("html_url")})
    return out


def merge_allowed(checks: list[dict[str, Any]]) -> bool:
    """True iff every non-Bugbot check is non-failing (or absent)."""
    return not blocking_ci_failures(checks)
