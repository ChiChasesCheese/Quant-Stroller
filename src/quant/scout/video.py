"""YouTube video-content scout: channel listings, search, and transcripts.

The third scout source (the first two: arXiv / GitHub). Video is the main vehicle for quant
bloggers' shared experience; once turned into text it goes through the same insight-tiering
pipeline as papers/repos (``insights.video_digest``).

Open-source deps (optional ``[video]`` extra, not force-installed in the main env):

* **yt-dlp** — channel video listing / search; flat extraction pulls metadata only and never downloads video;
* **youtube-transcript-api** — subtitle/CC text (manual or auto-generated), no API key needed.

Both are lazy-imported; calling a fetcher without the extra installed raises a
clear ``ScoutDependencyError`` naming ``uv sync --extra video``. Network failures keep using
:class:`~quant.scout.sources.ScoutNetworkError` (naming the host that needs allowlisting).

Every fetcher accepts an injectable seam (``extract=`` / ``fetch=``) so tests run
with zero network and without the extra installed — same pattern as the
``client=`` injection in ``sources.py``.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from typing import Any

from quant.scout.models import VideoItem, VideoTranscript
from quant.scout.sources import ScoutNetworkError

#: transcript language preference: English first (four of five seed channels),
#: then simplified/traditional Chinese variants.
DEFAULT_TRANSCRIPT_LANGUAGES: tuple[str, ...] = ("en", "zh-Hans", "zh-CN", "zh", "zh-Hant")

_YT = "https://www.youtube.com"

ExtractFn = Callable[[str, dict[str, Any]], dict[str, Any]]
TranscriptFn = Callable[[str, tuple[str, ...]], VideoTranscript]


class ScoutDependencyError(RuntimeError):
    """The [video] extra isn't installed in this environment."""


class TranscriptUnavailableError(RuntimeError):
    """The video exists but has no fetchable transcript (disabled / no CC)."""


def channel_url(channel: str) -> str:
    """Normalize ``@handle`` / ``handle`` / full URL to the channel's videos tab."""
    if channel.startswith(("http://", "https://")):
        return (
            channel if channel.rstrip("/").endswith("/videos") else f"{channel.rstrip('/')}/videos"
        )
    handle = channel if channel.startswith("@") else f"@{channel}"
    return f"{_YT}/{handle}/videos"


def _ytdlp_env_opts() -> dict[str, Any]:
    """Two escape valves for bulk harvesting, passed straight from env vars to yt-dlp:

    * ``QUANT_YT_COOKIES`` — path of a Netscape-format cookie file (exported from a browser). When
      batch scraping from a cloud IP triggers "Sign in to confirm you're not a bot", sending an
      account cookie is the official FAQ fix.
    * ``QUANT_YT_PROXY``  — proxy URL (e.g. a residential proxy), to get out of a flagged IP range.

    Setting neither = behaviour unchanged. Batch harvesting on a non-cloud IP (e.g. fornax)
    usually needs neither.
    """
    opts: dict[str, Any] = {}
    cookies = os.environ.get("QUANT_YT_COOKIES", "")
    if cookies:
        opts["cookiefile"] = cookies
    proxy = os.environ.get("QUANT_YT_PROXY", "")
    if proxy:
        opts["proxy"] = proxy
    return opts


def _ytdlp_extract(url: str, opts: dict[str, Any]) -> dict[str, Any]:
    """Default extractor: yt-dlp flat metadata pull (no download)."""
    try:
        import yt_dlp
    except ImportError as exc:  # pragma: no cover - env-dependent
        raise ScoutDependencyError(
            "yt-dlp is not installed; run `uv sync --extra video` to enable the video scout."
        ) from exc
    try:
        with yt_dlp.YoutubeDL({**opts, **_ytdlp_env_opts()}) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:  # pragma: no cover - network-dependent
        raise ScoutNetworkError(
            f"could not reach www.youtube.com for {url!r}: {exc}. If running in a "
            "restricted sandbox, add 'www.youtube.com' to the network allowlist; if the "
            "error says 'Sign in to confirm', set QUANT_YT_COOKIES (browser cookie export) "
            "or run the harvest from a non-datacenter IP (e.g. fornax)."
        ) from exc
    return dict(info or {})


def _flat_opts(limit: int | None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
    }
    if limit is not None:
        opts["playlistend"] = int(limit)
    return opts


def _parse_entries(info: dict[str, Any]) -> list[VideoItem]:
    channel = str(info.get("channel") or info.get("uploader") or "")
    channel_id = str(info.get("channel_id") or "")
    items: list[VideoItem] = []
    for e in info.get("entries") or []:
        if not e:
            continue
        vid = str(e.get("id") or "")
        dur = e.get("duration")
        views = e.get("view_count")
        items.append(
            VideoItem(
                video_id=vid,
                title=str(e.get("title") or ""),
                url=str(e.get("url") or f"{_YT}/watch?v={vid}"),
                channel=str(e.get("channel") or channel),
                channel_id=str(e.get("channel_id") or channel_id),
                duration_s=int(dur) if dur is not None else None,
                view_count=int(views) if views is not None else None,
                description=str(e.get("description") or ""),
            )
        )
    return items


def channel_videos(
    channel: str,
    *,
    limit: int | None = None,
    extract: ExtractFn | None = None,
) -> list[VideoItem]:
    """List a channel's videos (newest first), metadata only.

    ``channel`` accepts ``@handle``, a bare handle, or a full channel URL.
    """
    fn = extract or _ytdlp_extract
    info = fn(channel_url(channel), _flat_opts(limit))
    return _parse_entries(info)


def search_videos(
    query: str,
    *,
    limit: int = 20,
    extract: ExtractFn | None = None,
) -> list[VideoItem]:
    """YouTube search via yt-dlp's ``ytsearchN:`` pseudo-URL (no API key)."""
    if limit <= 0:
        return []
    fn = extract or _ytdlp_extract
    info = fn(f"ytsearch{int(limit)}:{query}", _flat_opts(None))
    return _parse_entries(info)


def _api_fetch_transcript(video_id: str, languages: tuple[str, ...]) -> VideoTranscript:
    """Default transcript fetcher via youtube-transcript-api."""
    try:
        from youtube_transcript_api import (
            NoTranscriptFound,
            TranscriptsDisabled,
            VideoUnavailable,
            YouTubeTranscriptApi,
        )
        from youtube_transcript_api._errors import CouldNotRetrieveTranscript
    except ImportError as exc:  # pragma: no cover - env-dependent
        raise ScoutDependencyError(
            "youtube-transcript-api is not installed; run `uv sync --extra video`."
        ) from exc
    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=list(languages))
    except (NoTranscriptFound, TranscriptsDisabled, VideoUnavailable) as exc:
        raise TranscriptUnavailableError(f"no transcript for {video_id}: {exc}") from exc
    except CouldNotRetrieveTranscript as exc:  # network / block — allowlist hint
        raise ScoutNetworkError(
            f"could not fetch transcript for {video_id}: {exc}. If running in a "
            "restricted sandbox, add 'www.youtube.com' to the network allowlist."
        ) from exc
    text = " ".join(s.text.strip() for s in fetched.snippets if s.text.strip())
    return VideoTranscript(
        video_id=video_id,
        language=str(fetched.language_code),
        is_generated=bool(fetched.is_generated),
        text=text,
    )


def _parse_json3(payload: dict[str, Any]) -> str:
    """Join a YouTube json3 caption payload's segments into one clean string."""
    parts: list[str] = []
    for event in payload.get("events") or []:
        for seg in event.get("segs") or []:
            parts.append(str(seg.get("utf8", "")))
    return " ".join("".join(parts).split())


def _httpx_get_json(url: str) -> dict[str, Any]:  # pragma: no cover - network-dependent
    import httpx

    try:
        resp = httpx.get(url, timeout=30.0)
    except httpx.HTTPError as exc:
        raise ScoutNetworkError(f"could not fetch caption track: {exc}") from exc
    if resp.status_code >= 400:
        raise ScoutNetworkError(f"caption track returned HTTP {resp.status_code}")
    import json as _json

    return dict(_json.loads(resp.text))


def _ytdlp_fetch_transcript(
    video_id: str,
    languages: tuple[str, ...],
    *,
    extract: ExtractFn | None = None,
    http_get: Callable[[str], dict[str, Any]] | None = None,
) -> VideoTranscript:
    """Transcript channel B: yt-dlp full extract -> caption-track json3 direct fetch.

    Measured (2026-07-10, cloud IP): when the innertube path of youtube-transcript-api is
    rate-limited, this yt-dlp player-spoofing + direct timedtext fetch channel still works — it
    is the workhorse of bulk transcription, at the cost of one extra full page extraction per
    video (~2-4s). Manual subs take priority over auto captions.
    """
    ex = extract or _ytdlp_extract
    get = http_get or _httpx_get_json
    info = ex(
        f"{_YT}/watch?v={video_id}", {"quiet": True, "no_warnings": True, "skip_download": True}
    )
    manual = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    for pool, generated in ((manual, False), (auto, True)):
        for lang in languages:
            tracks = pool.get(lang) or []
            for t in tracks:
                if t.get("ext") == "json3" and t.get("url"):
                    text = _parse_json3(get(str(t["url"])))
                    return VideoTranscript(
                        video_id=video_id, language=lang, is_generated=generated, text=text
                    )
    raise TranscriptUnavailableError(
        f"no json3 caption track for {video_id} in languages {languages}"
    )


#: default transcript channel chain: the light API first, the resilient yt-dlp
#: path when the API is blocked (cloud-IP rate limiting).
DEFAULT_TRANSCRIPT_CHANNELS: tuple[TranscriptFn, ...] = (
    _api_fetch_transcript,
    _ytdlp_fetch_transcript,
)


def video_transcript(
    video_id: str,
    *,
    languages: Sequence[str] = DEFAULT_TRANSCRIPT_LANGUAGES,
    fetch: TranscriptFn | None = None,
    channels: Sequence[TranscriptFn] | None = None,
) -> VideoTranscript:
    """Fetch one video's transcript text, preferring ``languages`` in order.

    Tries each channel in ``channels`` (default: API then yt-dlp json3);
    a :class:`ScoutNetworkError` falls through to the next channel, so a
    cloud-IP block on the API path degrades to the yt-dlp path instead of
    failing the harvest. :class:`TranscriptUnavailableError` (the video truly
    has no captions) stops the chain immediately — callers harvesting a whole
    channel should catch it and skip.
    """
    if fetch is not None:  # explicit seam wins (tests / custom backends)
        return fetch(video_id, tuple(languages))
    chain = tuple(channels) if channels is not None else DEFAULT_TRANSCRIPT_CHANNELS
    last: ScoutNetworkError | None = None
    for fn in chain:
        try:
            return fn(video_id, tuple(languages))
        except ScoutNetworkError as exc:
            last = exc
    raise last if last is not None else ScoutNetworkError("no transcript channel configured")
