"""ReviewEvent → ReviewFinding with severity / category / stable id."""

from __future__ import annotations

import hashlib
import re

from quant.review.models import Category, ReviewEvent, ReviewFinding, Severity

_SECURITY = re.compile(r"(?i)\b(security|injection|xss|secret|credential|rce)\b")
_DOCS = re.compile(r"(?i)\b(docs?/|documentation|design doc|mkdocs|link to)\b")
_CHANGELOG = re.compile(r"(?i)\bchangelog\b|更新日志")
_TEST = re.compile(r"(?i)\b(test|pytest|coverage|断言)\b")
_COUPLING = re.compile(r"(?i)\b(coupl|cohesion|import boundary|stdlib-only)\b")
_NIT = re.compile(r"(?i)^\s*nit\b|\bnit:")
_STYLE = re.compile(r"(?i)\b(style|formatting|rename|typo)\b")


def _title_from(event: ReviewEvent) -> str:
    if event.title and event.kind == "check":
        return event.title
    first = event.body.strip().splitlines()[0] if event.body.strip() else "review finding"
    # strip markdown bold / headers
    first = re.sub(r"^[#*\s]+", "", first)
    return first[:120]


def _category(event: ReviewEvent) -> Category:
    blob = f"{event.path or ''}\n{event.body}"
    if event.source == "ci":
        return "correctness"
    if _SECURITY.search(blob):
        return "security"
    if event.path and event.path.startswith("docs/"):
        return "docs"
    if _CHANGELOG.search(blob):
        return "changelog"
    if _DOCS.search(blob):
        return "docs"
    if _COUPLING.search(blob):
        return "coupling"
    if _TEST.search(blob) and not event.path:
        return "test"
    if event.source == "bugbot":
        return "correctness"
    return "other"


def _severity(event: ReviewEvent, category: Category) -> Severity:
    if event.source == "ci":
        return "blocker"
    if _NIT.search(event.body) or (category == "other" and _STYLE.search(event.body)):
        return "nit"
    if category == "security":
        return "blocker"
    if event.source == "bugbot" or category in {"correctness", "coupling", "design"}:
        return "major" if event.source != "bugbot" else "blocker"
    if category in {"docs", "changelog", "test"}:
        return "major"
    return "minor"


def _finding_id(pr: int, event: ReviewEvent, category: Category) -> str:
    norm = re.sub(r"\s+", " ", event.body.strip().lower())
    key = f"{event.source}|{event.path or ''}|{event.line or ''}|{category}|{norm}"
    digest = hashlib.sha1(key.encode()).hexdigest()[:12]
    return digest


def normalize_events(events: list[ReviewEvent], *, pr: int) -> list[ReviewFinding]:
    """Classify events into findings; stable ids across identical re-syncs."""
    out: list[ReviewFinding] = []
    seen: set[str] = set()
    for event in events:
        category = _category(event)
        severity = _severity(event, category)
        fid = _finding_id(pr, event, category)
        if fid in seen:
            continue
        seen.add(fid)
        out.append(
            ReviewFinding(
                finding_id=fid,
                pr=pr,
                source=event.source,
                severity=severity,
                category=category,
                title=_title_from(event),
                body=event.body,
                path=event.path,
                line=event.line,
                author=event.author,
            )
        )
    return out
