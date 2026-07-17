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
    assert "## Scout 洞见线索" in text
    assert "盘口失衡日内信号" in text
    assert "https://youtu.be/v1" in text
    assert text.startswith("# 策略研究 backlog")  # existing content preserved
    # ticket-level attribution: must read as machine-sourced, not a session/manual entry
    assert "Scout 自动挖掘" in text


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


def test_append_backlog_entry_tags_scout_origin_not_session(tmp_path: Path) -> None:
    """A manually-added session ticket in the same file must stay untagged, so the
    Scout tag on the new entry is the only thing distinguishing provenance."""
    f = tmp_path / "risk.md"
    f.write_text("# risk backlog\n\n- [ ] **人工加的票**(2026-01-01):session 讨论加的,不走 Scout\n")
    p = append_backlog_entry(
        "risk",
        title="危机成本压力档",
        body="b",
        source="research/video_scout/layers/execution-layer.md",
        date="2026-07-10",
        root=tmp_path,
    )
    text = p.read_text()
    manual_line = next(line for line in text.splitlines() if "人工加的票" in line)
    scout_line = next(line for line in text.splitlines() if "危机成本压力档" in line)
    assert "Scout 自动挖掘" not in manual_line
    assert "Scout 自动挖掘" in scout_line


def test_append_backlog_entry_unknown_module_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown backlog module"):
        append_backlog_entry(
            "nonexistent-module", title="t", body="b", source="s", date="d", root=tmp_path
        )


def test_append_backlog_entry_inserts_into_existing_section(tmp_path: Path) -> None:
    """When ## Scout 洞见线索 already exists, insert under it — do not append a second header."""
    f = tmp_path / "data.md"
    f.write_text(
        "# data backlog\n\n## Scout 洞见线索\n\n- [ ] **旧线索**(Scout 自动挖掘 · 2026-01-01,"
        "来源 `s`):旧\n\n## 其它\n\n人工段落\n"
    )
    append_backlog_entry(
        "data",
        title="新线索",
        body="机制一句话",
        source="arXiv:1",
        date="2026-07-17",
        root=tmp_path,
    )
    text = f.read_text()
    assert text.count("## Scout 洞见线索") == 1
    # new entry sits under the scout section, before the later ## 其它 block
    scout_i = text.index("## Scout 洞见线索")
    new_i = text.index("新线索")
    other_i = text.index("## 其它")
    assert scout_i < new_i < other_i
    assert "人工段落" in text


# ------------------------------------------------------------------ yt-dlp transcript channel


def test_parse_json3_joins_segments() -> None:
    from quant.scout.video import _parse_json3

    payload = {
        "events": [
            {"segs": [{"utf8": "hello "}, {"utf8": "world"}]},
            {"tt": 1},  # no segs — ignored
            {"segs": [{"utf8": "\n again"}]},
        ]
    }
    assert _parse_json3(payload) == "hello world again"


def test_ytdlp_transcript_prefers_manual_over_auto() -> None:
    from quant.scout.video import _ytdlp_fetch_transcript

    info = {
        "subtitles": {"en": [{"ext": "json3", "url": "https://sub/manual"}]},
        "automatic_captions": {"en": [{"ext": "json3", "url": "https://sub/auto"}]},
    }
    fetched_urls: list[str] = []

    def fake_get(url: str) -> dict[str, Any]:
        fetched_urls.append(url)
        return {"events": [{"segs": [{"utf8": "manual text"}]}]}

    tr = _ytdlp_fetch_transcript("vid1", ("en",), extract=lambda url, opts: info, http_get=fake_get)
    assert fetched_urls == ["https://sub/manual"]
    assert tr.text == "manual text"
    assert tr.is_generated is False
    assert tr.language == "en"


def test_ytdlp_transcript_auto_caption_fallback_language_order() -> None:
    from quant.scout.video import _ytdlp_fetch_transcript

    info = {
        "subtitles": {},
        "automatic_captions": {"zh-Hans": [{"ext": "json3", "url": "https://sub/zh"}]},
    }
    tr = _ytdlp_fetch_transcript(
        "vid1",
        ("en", "zh-Hans"),
        extract=lambda url, opts: info,
        http_get=lambda url: {"events": [{"segs": [{"utf8": "中文"}]}]},
    )
    assert tr.language == "zh-Hans"
    assert tr.is_generated is True


def test_ytdlp_transcript_no_tracks_raises_unavailable() -> None:
    from quant.scout.video import _ytdlp_fetch_transcript

    with pytest.raises(TranscriptUnavailableError):
        _ytdlp_fetch_transcript(
            "vid1", ("en",), extract=lambda url, opts: {}, http_get=lambda url: {}
        )


def test_video_transcript_chain_falls_back_on_network_error() -> None:
    """api channel blocked (cloud IP) -> ytdlp channel serves the transcript."""
    calls: list[str] = []

    def blocked_api(video_id: str, languages: tuple[str, ...]) -> VideoTranscript:
        calls.append("api")
        raise ScoutNetworkError("blocked")

    def ytdlp_ok(video_id: str, languages: tuple[str, ...]) -> VideoTranscript:
        calls.append("ytdlp")
        return VideoTranscript(video_id=video_id, language="en", is_generated=True, text="t")

    from quant.scout import video as vmod

    tr = video_transcript("v1", channels=(blocked_api, ytdlp_ok))
    assert calls == ["api", "ytdlp"]
    assert tr.text == "t"
    assert vmod  # imported without error


def test_video_transcript_chain_all_blocked_raises_last_error() -> None:
    def blocked(video_id: str, languages: tuple[str, ...]) -> VideoTranscript:
        raise ScoutNetworkError("blocked")

    with pytest.raises(ScoutNetworkError):
        video_transcript("v1", channels=(blocked, blocked))


# ------------------------------------------------------------------ video catalog store


def _item(vid: str, title: str = "T", channel: str = "C") -> VideoItem:
    return VideoItem(
        video_id=vid,
        title=title,
        url=f"https://youtu.be/{vid}",
        channel=channel,
        channel_id="cid",
        duration_s=60,
        view_count=5,
    )


def test_catalog_upsert_and_point_query(tmp_path: Path) -> None:
    from quant.scout.video_store import VideoCatalog

    cat = VideoCatalog(tmp_path)
    new1 = cat.upsert_videos("quantpy", [_item("v1", "Alpha"), _item("v2", "Beta")])
    assert [v.video_id for v in new1] == ["v1", "v2"]
    new2 = cat.upsert_videos("quantpy", [_item("v2", "Beta"), _item("v3", "Gamma")])
    assert [v.video_id for v in new2] == ["v3"]  # only v3 is new — idempotent by video_id
    row = cat.get("v2")
    assert row is not None and row["title"] == "Beta"
    assert row["transcript_status"] == "pending"
    df = cat.frame()
    assert len(df) == 3
    assert (tmp_path / "catalog.csv").exists()


def test_catalog_record_transcript_and_text_roundtrip(tmp_path: Path) -> None:
    from quant.scout.video_store import VideoCatalog

    cat = VideoCatalog(tmp_path)
    cat.upsert_videos("quantpy", [_item("v1")])
    tr = VideoTranscript(video_id="v1", language="en", is_generated=True, text="hello there")
    cat.record_transcript(tr)
    row = cat.get("v1")
    assert row is not None
    assert row["transcript_status"] == "ok"
    assert row["transcript_chars"] == 11
    assert cat.transcript_text("v1") == "hello there"
    # reload from disk — state persists
    cat2 = VideoCatalog(tmp_path)
    assert cat2.get("v1")["transcript_status"] == "ok"  # type: ignore[index]


def test_catalog_mark_unavailable_and_pending_filter(tmp_path: Path) -> None:
    from quant.scout.video_store import VideoCatalog

    cat = VideoCatalog(tmp_path)
    cat.upsert_videos("a", [_item("v1"), _item("v2")])
    cat.upsert_videos("b", [_item("v3")])
    cat.mark_unavailable("v1")
    pend_all = cat.pending()
    assert [r["video_id"] for r in pend_all] == ["v2", "v3"]
    pend_a = cat.pending(channel_key="a")
    assert [r["video_id"] for r in pend_a] == ["v2"]


def test_harvest_transcripts_checkpoints_and_stops_on_block(tmp_path: Path) -> None:
    from quant.scout.video_store import VideoCatalog, harvest_transcripts

    cat = VideoCatalog(tmp_path)
    cat.upsert_videos("a", [_item("v1"), _item("v2"), _item("v3"), _item("v4")])

    def fn(video_id: str, **kw: Any) -> VideoTranscript:
        if video_id == "v2":
            raise TranscriptUnavailableError("none")
        if video_id == "v3":
            raise ScoutNetworkError("blocked")
        return VideoTranscript(video_id=video_id, language="en", is_generated=True, text="x")

    stats = harvest_transcripts(cat, transcript_fn=fn, sleep_s=0.0)
    # v1 ok, v2 unavailable, v3 blocked -> stop the batch; v3 AND v4 stay pending
    assert stats == {"ok": 1, "unavailable": 1, "blocked": 1, "remaining": 2}
    assert cat.get("v1")["transcript_status"] == "ok"  # type: ignore[index]
    assert cat.get("v2")["transcript_status"] == "unavailable"  # type: ignore[index]
    assert cat.get("v3")["transcript_status"] == "pending"  # type: ignore[index]
    assert cat.get("v4")["transcript_status"] == "pending"  # type: ignore[index]


def test_ytdlp_env_opts_plumbs_cookies_and_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    from quant.scout.video import _ytdlp_env_opts

    monkeypatch.delenv("QUANT_YT_COOKIES", raising=False)
    monkeypatch.delenv("QUANT_YT_PROXY", raising=False)
    assert _ytdlp_env_opts() == {}  # unset -> behavior unchanged
    monkeypatch.setenv("QUANT_YT_COOKIES", "/tmp/cookies.txt")
    monkeypatch.setenv("QUANT_YT_PROXY", "socks5://127.0.0.1:1080")
    assert _ytdlp_env_opts() == {
        "cookiefile": "/tmp/cookies.txt",
        "proxy": "socks5://127.0.0.1:1080",
    }
