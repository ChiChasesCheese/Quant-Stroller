"""Parse a GitHub PR activity payload into ReviewEvent rows.

Payload shape (assembled by :mod:`quant.review.gh` or a test fixture)::

    {
      "number": 42,
      "reviews": [...],          # pull request reviews
      "comments": [...],         # review comments (inline)
      "issue_comments": [...],   # top-level PR conversation
      "checks": [...],           # check runs / status
    }

Network never happens here — the caller injects already-fetched JSON.
"""

from __future__ import annotations

import re
from typing import Any

from quant.review.models import ReviewEvent, Source

_BUGBOT_LOGIN = re.compile(r"(?i)(cursor|bugbot)")
_BUGBOT_BODY = re.compile(r"(?i)(\*\*bugbot\*\*|<!--\s*bugbot|fix in cursor|fix in web)")
_BUGBOT_CHECK = re.compile(r"(?i)cursor\s*bugbot")


def _login(user: Any) -> str:
    if isinstance(user, dict):
        return str(user.get("login") or "")
    return str(user or "")


def is_bugbot(*, login: str = "", body: str = "", check_name: str = "") -> bool:
    """Attribute a comment/check to Cursor Bugbot / Cloud Reviewer."""
    if check_name and _BUGBOT_CHECK.search(check_name):
        return True
    if login and _BUGBOT_LOGIN.search(login):
        return True
    return bool(body and _BUGBOT_BODY.search(body))


def _source_for(*, login: str, body: str) -> Source:
    return "bugbot" if is_bugbot(login=login, body=body) else "human"


def parse_pr_activity(payload: dict[str, Any]) -> list[ReviewEvent]:
    """Normalize a PR activity dict into ordered ReviewEvent rows."""
    events: list[ReviewEvent] = []

    for row in payload.get("reviews") or []:
        body = str(row.get("body") or "").strip()
        if not body:
            continue
        login = _login(row.get("user"))
        events.append(
            ReviewEvent(
                source=_source_for(login=login, body=body),
                kind="review",
                body=body,
                author=login,
                title=str(row.get("state") or "REVIEW"),
                external_id=str(row.get("id")) if row.get("id") is not None else None,
                created_at=row.get("submitted_at") or row.get("created_at"),
            )
        )

    for row in payload.get("comments") or []:
        body = str(row.get("body") or "").strip()
        if not body:
            continue
        login = _login(row.get("user"))
        line = row.get("line")
        events.append(
            ReviewEvent(
                source=_source_for(login=login, body=body),
                kind="inline",
                body=body,
                author=login,
                path=row.get("path"),
                line=int(line) if line is not None else None,
                external_id=str(row.get("id")) if row.get("id") is not None else None,
                created_at=row.get("created_at"),
            )
        )

    for row in payload.get("issue_comments") or []:
        body = str(row.get("body") or "").strip()
        if not body:
            continue
        login = _login(row.get("user"))
        events.append(
            ReviewEvent(
                source=_source_for(login=login, body=body),
                kind="issue_comment",
                body=body,
                author=login,
                external_id=str(row.get("id")) if row.get("id") is not None else None,
                created_at=row.get("created_at"),
            )
        )

    for row in payload.get("checks") or []:
        name = str(row.get("name") or "")
        conclusion = str(row.get("conclusion") or "")
        if is_bugbot(check_name=name):
            # Attribution only — findings live in inline/review comments.
            continue
        if conclusion not in {"failure", "timed_out", "cancelled"}:
            continue
        events.append(
            ReviewEvent(
                source="ci",
                kind="check",
                body=f"check {name!r} conclusion={conclusion}",
                author="github-actions",
                title=name,
                external_id=row.get("html_url"),
            )
        )

    return events
