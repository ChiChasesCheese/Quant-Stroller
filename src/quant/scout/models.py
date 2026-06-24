"""Typed records returned by the scout sources.

Kept deliberately small and JSON-serialisable so an agent can call a scout
function (or the ``quant scout`` CLI) and parse the result without any quant
domain knowledge.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class ArxivPaper:
    """One arXiv preprint (subset of the Atom entry we care about)."""

    arxiv_id: str
    title: str
    summary: str
    authors: tuple[str, ...]
    categories: tuple[str, ...]
    published: str  # ISO-8601 string straight from the feed
    updated: str
    url: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class GitHubRepo:
    """One GitHub repository from the search API."""

    full_name: str
    description: str
    url: str
    stars: int
    pushed_at: str
    language: str
    topics: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
