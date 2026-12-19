"""Douyin content scout: Evil0ctal-style API harvesting + local ASR transcription.

The feasibility verdict is in ``research/video_scout/douyin-feasibility.md``: Douyin has no public
subtitle track, so "a downloader + local ASR" is required. This module is the landing of that
architecture — **the harvesting layer does not fight anti-scraping itself**, but points at an
Evil0ctal `Douyin_TikTok_Download_API` instance (self-hosted Docker or the public demo
``https://douyin.wtf``; the endpoint shape was measured online on 2026-07-10): signing
(a_bogus/msToken) and cookie freshness are that layer's job, and when it breaks you just upgrade
the image — this module needs no change.

Config: the ``QUANT_DOUYIN_API`` env var (or ``DouyinClient(base_url=...)``) points at the
instance; when unset, ``ScoutDependencyError`` is raised explaining how to set one up. Network
failures keep using ``ScoutNetworkError``.

Transcription: ``douyin_transcript(video, fetch_audio=, transcribe=)`` — both seams are injectable;
by default ``fetch_audio`` downloads the audio with httpx and ``transcribe`` goes through
FunASR/Paraformer (Chinese CER about half of whisper's, 25x real-time on CPU; lazy import, with
install guidance when the dependency is missing). The output is the same ``VideoTranscript`` as
the YouTube route, so downstream (catalog / video_digest / distillation / backlog) is fully
reused. Media files are only a relay for ASR, **never archived, never distributed**.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from quant.scout.models import DouyinVideo, VideoTranscript
from quant.scout.sources import ScoutNetworkError
from quant.scout.video import ScoutDependencyError

_ENV_VAR = "QUANT_DOUYIN_API"
_TIMEOUT = 30.0

FetchAudioFn = Callable[[DouyinVideo, Path], Path]
TranscribeFn = Callable[[Path], str]


def parse_aweme(item: dict[str, Any]) -> DouyinVideo:
    """Map one aweme payload (Evil0ctal passthrough of Douyin's schema) to our model."""
    aweme_id = str(item.get("aweme_id") or "")
    author = item.get("author") or {}
    video = item.get("video") or {}
    stats = item.get("statistics") or {}
    dur_ms = video.get("duration")
    play_addr = (video.get("play_addr") or {}).get("url_list") or []
    return DouyinVideo(
        aweme_id=aweme_id,
        desc=str(item.get("desc") or ""),
        url=f"https://www.douyin.com/video/{aweme_id}",
        author=str(author.get("nickname") or ""),
        sec_uid=str(author.get("sec_uid") or ""),
        duration_s=int(dur_ms) // 1000 if dur_ms is not None else None,
        digg_count=int(stats["digg_count"]) if stats.get("digg_count") is not None else None,
        play_count=int(stats["play_count"]) if stats.get("play_count") is not None else None,
        create_time=int(item["create_time"]) if item.get("create_time") is not None else None,
        audio_url=str(play_addr[0]) if play_addr else "",
    )


class DouyinClient:
    """Thin client over an Evil0ctal Douyin_TikTok_Download_API instance."""

    def __init__(self, base_url: str | None = None, *, http: httpx.Client | None = None) -> None:
        resolved = base_url or os.environ.get(_ENV_VAR, "")
        if not resolved:
            raise ScoutDependencyError(
                f"no Douyin API instance configured: set {_ENV_VAR} to a running "
                "Evil0ctal Douyin_TikTok_Download_API instance (self-hosted Docker "
                "or the public demo https://douyin.wtf). Setup + caveats: "
                "research/video_scout/douyin-feasibility.md"
            )
        self.base_url = resolved.rstrip("/")
        self._http = http or httpx.Client(timeout=_TIMEOUT)

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            resp = self._http.get(url, params=params)
        except httpx.HTTPError as exc:
            raise ScoutNetworkError(
                f"could not reach douyin API at {self.base_url}: {exc}"
            ) from exc
        if resp.status_code >= 400:
            raise ScoutNetworkError(
                f"douyin API {self.base_url} returned HTTP {resp.status_code}: "
                f"{resp.text[:200]} (when the signature/cookie has expired, upgrade the API instance image)"
            )
        payload = dict(resp.json())
        return dict(payload.get("data") or {})

    def video(self, aweme_id: str) -> DouyinVideo:
        """One video's metadata by aweme_id."""
        data = self._get("/api/douyin/web/fetch_one_video", {"aweme_id": aweme_id})
        return parse_aweme(dict(data.get("aweme_detail") or data))

    def user_videos(
        self, sec_uid: str, *, max_cursor: int = 0, count: int = 20
    ) -> tuple[list[DouyinVideo], int, bool]:
        """One page of a user's posted videos; returns (videos, next_cursor, has_more)."""
        data = self._get(
            "/api/douyin/web/fetch_user_post_videos",
            {"sec_user_id": sec_uid, "max_cursor": max_cursor, "count": count},
        )
        videos = [parse_aweme(a) for a in data.get("aweme_list") or []]
        return videos, int(data.get("max_cursor") or 0), bool(data.get("has_more"))

    def user_videos_all(self, sec_uid: str, *, max_pages: int = 25) -> list[DouyinVideo]:
        """Paginate a user's full posted-video list (bounded by max_pages)."""
        out: list[DouyinVideo] = []
        cursor = 0
        for _ in range(max_pages):
            videos, cursor, has_more = self.user_videos(sec_uid, max_cursor=cursor)
            out.extend(videos)
            if not has_more:
                break
        return out


def _httpx_fetch_audio(video: DouyinVideo, dest: Path) -> Path:  # pragma: no cover - network
    """Default audio fetch: download the media stream for local ASR (never archived)."""
    if not video.audio_url:
        raise ScoutNetworkError(f"aweme {video.aweme_id} has no media url in its payload")
    dest.mkdir(parents=True, exist_ok=True)
    p = dest / f"{video.aweme_id}.mp4"
    with httpx.stream("GET", video.audio_url, timeout=60.0, follow_redirects=True) as r:
        if r.status_code >= 400:
            raise ScoutNetworkError(f"media fetch HTTP {r.status_code} for {video.aweme_id}")
        with p.open("wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    return p


def _funasr_transcribe(audio_path: Path) -> str:  # pragma: no cover - heavy optional dep
    """Default ASR: FunASR Paraformer-large (first choice for Chinese, CPU is enough, supports finance hot words)."""
    try:
        from funasr import AutoModel
    except ImportError as exc:
        raise ScoutDependencyError(
            "funasr is not installed; `uv pip install funasr modelscope torch --index-url "
            "https://pypi.org/simple` (CPU ok, ~2GB models on first run), or inject a "
            "custom transcribe= callable (e.g. faster-whisper)."
        ) from exc
    model = AutoModel(model="paraformer-zh", vad_model="fsmn-vad", punc_model="ct-punc")
    result = model.generate(input=str(audio_path))
    return " ".join(str(seg.get("text", "")) for seg in result)


def douyin_transcript(
    video: DouyinVideo,
    *,
    fetch_audio: FetchAudioFn | None = None,
    transcribe: TranscribeFn | None = None,
    workdir: Path | str = Path("data/douyin_audio"),
    keep_audio: bool = False,
) -> VideoTranscript:
    """Download one video's audio, ASR it, return the same VideoTranscript shape
    the YouTube path produces — downstream triage/catalog code is source-agnostic.

    The intermediate media file is deleted after transcription unless
    ``keep_audio=True`` (research keeps only text, not media).
    """
    fa = fetch_audio or _httpx_fetch_audio
    ts = transcribe or _funasr_transcribe
    audio = fa(video, Path(workdir))
    try:
        text = ts(audio)
    finally:
        if not keep_audio and audio.exists():
            audio.unlink()
    return VideoTranscript(
        video_id=video.aweme_id, language="zh", is_generated=True, text=" ".join(text.split())
    )
