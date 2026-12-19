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
class SocialPost:
    """One social post (Xiaohongshu note / X tweet) in a platform-agnostic shape.

    ``images`` are direct CDN URLs — the key information of a Xiaohongshu image-text note is
    often only in the images; after :func:`quant.scout.social.download_images` writes them to
    disk, the agent reads the images visually and distils them (the same division of labour as
    the video scout's "transcription belongs to the module, distillation to the agent").
    """

    platform: str  # "xhs" | "x"
    post_id: str
    url: str
    title: str
    text: str
    author: str
    images: tuple[str, ...] = field(default_factory=tuple)
    tags: tuple[str, ...] = field(default_factory=tuple)
    comments: tuple[str, ...] = field(default_factory=tuple)  # "author: text"
    created_at: str = ""
    like_count: int | None = None
    comment_count: int | None = None
    share_count: int | None = None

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
