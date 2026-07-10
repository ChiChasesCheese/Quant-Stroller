"""Video scout tests — no network, no yt-dlp/transcript-api import needed.

The fetchers take injectable ``extract`` / ``fetch_transcript`` seams (mirroring the
``client=`` injection in test_scout.py), so tests run without the [video] extra
installed and without touching youtube.com.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from quant.scout import ScoutNetworkError
from quant.scout.backlog import append_backlog_entry
from quant.scout.insights import video_digest
from quant.scout.models import VideoItem, VideoTranscript
from quant.scout.video import (
    TranscriptUnavailableError,
    channel_url,
    channel_videos,
    search_videos,
    video_transcript,
)

_FLAT_CHANNEL: dict[str, Any] = {
    "channel": "QuantPy",
    "channel_id": "UClT4BTqePQDxFHsnrSWQ8Wg",
    "entries": [
        {
            "id": "abc123",
            "title": "Options Market Making Explained",
            "url": "https://www.youtube.com/watch?v=abc123",
            "view_count": 104000,
            "duration": 3149,
            "description": "A veteran explains market making.",
        },
        {
            "id": "def456",
            "title": "Backtesting a momentum strategy in Python",
            "url": "https://www.youtube.com/watch?v=def456",
            "view_count": None,
            "duration": None,
            "description": None,
        },
    ],
}


# ------------------------------------------------------------------ channel_url


def test_channel_url_from_handle() -> None:
    assert channel_url("@QuantPy") == "https://www.youtube.com/@QuantPy/videos"


def test_channel_url_adds_missing_at() -> None:
    assert channel_url("QuantPy") == "https://www.youtube.com/@QuantPy/videos"


def test_channel_url_passthrough_full_url() -> None:
    url = "https://www.youtube.com/@QuantPy/videos"
    assert channel_url(url) == url


def test_channel_url_full_url_gets_videos_tab() -> None:
    assert (
        channel_url("https://www.youtube.com/@QuantPy") == "https://www.youtube.com/@QuantPy/videos"
    )


# ------------------------------------------------------------------ channel_videos


def test_channel_videos_parses_flat_entries() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_extract(url: str, opts: dict[str, Any]) -> dict[str, Any]:
        calls.append((url, opts))
        return _FLAT_CHANNEL

    videos = channel_videos("@QuantPy", extract=fake_extract)
    assert calls[0][0] == "https://www.youtube.com/@QuantPy/videos"
    assert len(videos) == 2
    v = videos[0]
    assert isinstance(v, VideoItem)
    assert v.video_id == "abc123"
    assert v.title == "Options Market Making Explained"
    assert v.channel == "QuantPy"
    assert v.channel_id == "UClT4BTqePQDxFHsnrSWQ8Wg"
    assert v.view_count == 104000
    assert v.duration_s == 3149
    # None fields normalize, never leak through
    assert videos[1].view_count is None
    assert videos[1].description == ""
    assert v.to_dict()["video_id"] == "abc123"


def test_channel_videos_limit_passed_to_extractor() -> None:
    seen: dict[str, Any] = {}

    def fake_extract(url: str, opts: dict[str, Any]) -> dict[str, Any]:
        seen.update(opts)
        return {"entries": []}

    channel_videos("@QuantPy", limit=7, extract=fake_extract)
    assert seen.get("playlistend") == 7


def test_channel_videos_network_error_wrapped() -> None:
    def boom(url: str, opts: dict[str, Any]) -> dict[str, Any]:
        raise ScoutNetworkError("could not reach www.youtube.com: boom")

    with pytest.raises(ScoutNetworkError, match="youtube"):
        channel_videos("@QuantPy", extract=boom)


# ------------------------------------------------------------------ search_videos


def test_search_videos_uses_ytsearch_prefix() -> None:
    calls: list[str] = []

    def fake_extract(url: str, opts: dict[str, Any]) -> dict[str, Any]:
        calls.append(url)
        return {"entries": [_FLAT_CHANNEL["entries"][0]]}

    out = search_videos("volatility risk premium", limit=5, extract=fake_extract)
    assert calls == ["ytsearch5:volatility risk premium"]
    assert out[0].video_id == "abc123"


# ------------------------------------------------------------------ transcripts


def test_video_transcript_joins_segments() -> None:
    def fake_fetch(video_id: str, languages: tuple[str, ...]) -> VideoTranscript:
        assert video_id == "abc123"
        assert "en" in languages
        return VideoTranscript(
            video_id="abc123", language="en", is_generated=True, text="hello world"
        )

    tr = video_transcript("abc123", fetch=fake_fetch)
    assert tr.text == "hello world"
    assert tr.to_dict()["language"] == "en"


def test_video_transcript_unavailable_is_typed() -> None:
    def fake_fetch(video_id: str, languages: tuple[str, ...]) -> VideoTranscript:
        raise TranscriptUnavailableError("no transcript for xyz")

    with pytest.raises(TranscriptUnavailableError):
        video_transcript("xyz", fetch=fake_fetch)


# ------------------------------------------------------------------ insights digest


def test_video_digest_classifies_by_title_and_description() -> None:
    videos = [
        VideoItem(
            video_id="v1",
            title="Trading illiquid microcap stocks",
            url="https://youtu.be/v1",
            channel="X",
            channel_id="cx",
            duration_s=100,
            view_count=10,
            description="capacity constraint niche",
        ),
        VideoItem(
            video_id="v2",
            title="Yet another RSI strategy",
            url="https://youtu.be/v2",
            channel="X",
            channel_id="cx",
            duration_s=100,
            view_count=10,
        ),
    ]
    insights = video_digest("2026-07-10", videos)
    assert len(insights) == 2
    assert insights[0].category == "capacity_niche"
    assert insights[0].tier == 1
    assert insights[0].origin == "auto:video"
    assert insights[0].source == "https://youtu.be/v1"
    # no keyword hit -> formula_space archive tier
    assert insights[1].category == "formula_space"
    assert insights[1].tier == 3


# ------------------------------------------------------------------ backlog append


def test_append_backlog_entry_creates_section_and_entry(tmp_path: Path) -> None:
    f = tmp_path / "strategy-research.md"
    f.write_text("# 策略研究 backlog\n\n既有内容\n")
    p = append_backlog_entry(
        "strategy-research",
        title="盘口失衡日内信号",
        body="视频提出 XX;缺 1m 深度数据,先挂起",
        source="https://youtu.be/v1",
        date="2026-07-10",
        root=tmp_path,
    )
    text = p.read_text()
    assert "## Scout 视频线索" in text
    assert "盘口失衡日内信号" in text
    assert "https://youtu.be/v1" in text
    assert text.startswith("# 策略研究 backlog")  # existing content preserved


def test_append_backlog_entry_idempotent_by_title(tmp_path: Path) -> None:
    f = tmp_path / "data.md"
    f.write_text("# data backlog\n")
    for _ in range(2):
        append_backlog_entry(
            "data",
            title="EODHD options chain 数据轴",
            body="b",
            source="s",
            date="2026-07-10",
            root=tmp_path,
        )
    assert f.read_text().count("EODHD options chain 数据轴") == 1


def test_append_backlog_entry_unknown_module_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown backlog module"):
        append_backlog_entry(
            "nonexistent-module", title="t", body="b", source="s", date="d", root=tmp_path
        )
