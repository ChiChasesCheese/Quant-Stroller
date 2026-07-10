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
class VideoItem:
    """One video from a channel listing or search (yt-dlp flat extraction).

    Flat extraction is metadata-only — nothing is downloaded. ``duration_s`` /
    ``view_count`` may be None when the flat entry omits them.
    """

    video_id: str
    title: str
    url: str
    channel: str
    channel_id: str
    duration_s: int | None
    view_count: int | None
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VideoTranscript:
    """The subtitle/CC text of one video, joined into a single string."""

    video_id: str
    language: str
    is_generated: bool
    text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DouyinVideo:
    """One Douyin video's metadata (from an Evil0ctal-style API instance).

    ``audio_url`` is the direct media URL used only for local ASR transcription —
    media is never redistributed (see research/video_scout/douyin-feasibility.md).
    """

    aweme_id: str
    desc: str
    url: str
    author: str
    sec_uid: str
    duration_s: int | None
    digg_count: int | None
    play_count: int | None
    create_time: int | None
    audio_url: str = ""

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
