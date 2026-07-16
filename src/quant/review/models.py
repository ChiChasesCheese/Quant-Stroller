"""Structured review types shared across ingest → plan → inbox → coord."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

Source = Literal["bugbot", "human", "ci", "rubric"]
Severity = Literal["blocker", "major", "minor", "nit"]
Category = Literal[
    "correctness",
    "security",
    "design",
    "docs",
    "changelog",
    "test",
    "coupling",
    "other",
]
Disposition = Literal["fix", "docs", "changelog", "argue", "skip"]


@dataclass(frozen=True)
class ReviewEvent:
    """Raw PR activity row before classification into a finding."""

    source: Source
    kind: str  # review | inline | issue_comment | check
    body: str
    author: str
    path: str | None = None
    line: int | None = None
    title: str | None = None
    external_id: str | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class ReviewFinding:
    finding_id: str
    pr: int
    source: Source
    severity: Severity
    category: Category
    title: str
    body: str
    path: str | None
    line: int | None
    author: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReviewFinding:
        return cls(
            finding_id=str(data["finding_id"]),
            pr=int(data["pr"]),
            source=data["source"],
            severity=data["severity"],
            category=data["category"],
            title=str(data["title"]),
            body=str(data["body"]),
            path=data.get("path"),
            line=data.get("line"),
            author=str(data.get("author", "")),
        )


@dataclass(frozen=True)
class ActionItem:
    finding_id: str
    disposition: Disposition
    summary: str
    path: str | None
    line: int | None
    severity: Severity
    category: Category


@dataclass(frozen=True)
class ActionPlan:
    pr: int
    items: tuple[ActionItem, ...]
    open_count: int
    skipped_nits: int
    overflow_count: int = 0
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pr": self.pr,
            "open_count": self.open_count,
            "skipped_nits": self.skipped_nits,
            "overflow_count": self.overflow_count,
            "note": self.note,
            "items": [asdict(i) for i in self.items],
        }
