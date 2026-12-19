"""Cron-friendly automatic entry for the video scout (harvest ①→tier ②→archive, all in one call).

``quant insights`` merges the "live scout → six-bucket classification → archive by day" of the
arXiv/GitHub sources into one idempotent command; the automatic steps of the video line
(``quant.scout.video`` + ``insights.video_digest``) used to be scattered across
``scout-video --sync`` / manual digest, with no matching single entry point.
This module fills the gap: ``run_video_insights`` refreshes the catalog and tiers the new video
metadata into the same ``research/insights/items/<insight_id>.json`` store (origin=``auto:video``),
so one scheduled Routine calling a single function keeps the video source in sync with the
arXiv/GitHub sources.

The division of labour is unchanged (see ``research/video_scout/README.md``): here we only do a
**metadata-level coarse screen** (steps ①②, always just a first-pass split of clickbait vs
substance); the distillation that actually reads the full transcript (③) + landing
routing (④: experiment / backlog / curated insight) remain the agent's job, untouched by automation.

The channel list is by default **derived from the catalog itself** (every channel already seen
in the catalog is re-harvested by channel_id), so adding a channel = ingest it once with
``scout-video --channel X --sync key``, after which the Routine picks it up automatically — the
catalog is the single source, no separate config file is needed. ``channels=`` can override explicitly.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from quant.scout.insights import save_insights, video_digest
from quant.scout.models import VideoItem
from quant.scout.sources import ScoutNetworkError
from quant.scout.triage import RawIdea
from quant.scout.video import channel_videos
from quant.scout.video_store import VideoCatalog

_YT = "https://www.youtube.com"

ChannelVideosFn = Callable[..., list[VideoItem]]


@dataclass(frozen=True)
class VideoInsightsReport:
    """Result of one ``run_video_insights``: how many channels were harvested, how many new videos, how many insights."""

    date: str
    channels_synced: int
    new_videos: int
    blocked: list[str]  # channel_keys that were rate-limited / unreachable
    tier_counts: dict[int, int]  # tier -> number of insights (produced by this tiering run)
    insight_paths: list[Path]

    def summary_line(self) -> str:
        blocked = f", blocked={self.blocked}" if self.blocked else ""
        t = self.tier_counts
        path = self.insight_paths[0] if self.insight_paths else "(no new entries)"
        return (
            f"video-insights[{self.date}]: {self.channels_synced} channels refreshed, "
            f"{self.new_videos} new videos, insights tier1={t.get(1, 0)} tier2={t.get(2, 0)} "
            f"tier3(formula archive)={t.get(3, 0)}{blocked} -> {path}"
        )


def catalog_channels(catalog: VideoCatalog) -> dict[str, str]:
    """Every channel in the catalog -> its channel page URL (re-harvested stably by channel_id).

    channel_id is more stable than the @handle (unaffected by renames) and is always in the
    catalog. An empty catalog returns an empty dict.
    """
    df = catalog.frame()
    if df.empty:
        return {}
    out: dict[str, str] = {}
    for _, row in df.iterrows():
        key = str(row["channel_key"])
        cid = str(row.get("channel_id") or "")
        if key and cid and key not in out:
            out[key] = f"{_YT}/channel/{cid}"
    return out


def harvest_video_ideas(
    *,
    date: str,
    catalog: VideoCatalog | None = None,
    channels: dict[str, str] | None = None,
    limit: int | None = None,
    channel_videos_fn: ChannelVideosFn = channel_videos,
    record_fn: Callable[[RawIdea], object] | None = None,
) -> list[RawIdea]:
    """Refresh video catalog listings and return NEW videos as ADR-0005 raw ideas.

    This is the triage-funnel sibling of :func:`run_video_insights`: it shares
    the catalog-derived channel list, per-channel soft-fail behavior, and
    ``VideoCatalog.upsert_videos`` de-duplication, but deliberately stops before
    ``video_digest`` / ``save_insights``. The caller decides where to record the
    returned :class:`~quant.scout.triage.RawIdea` events.

    **Per-channel immediate checkpoint** (the same invariant as :func:`run_video_insights`): when
    ``record_fn`` is passed (e.g. ``triage.record_raw_idea``), that channel's new ideas are first
    written to disk through it, **then** upserted into the catalog. The catalog is the source of
    truth for dedup; if the catalog advanced first and the consumer-side write-to-ledger waited
    until the whole loop finished, a mid-way crash followed by a rerun would skip those videos as
    "already known" — the leads would be lost permanently.
    When ``record_fn`` raises, that channel's catalog does not advance, and a retry naturally re-harvests.
    """
    catalog = catalog or VideoCatalog()
    channels = channels if channels is not None else catalog_channels(catalog)

    ideas: list[RawIdea] = []
    for key, ref in channels.items():
        try:
            videos = channel_videos_fn(ref, limit=limit)
        except ScoutNetworkError as exc:
            logger.warning("video-harvest: channel {} unavailable: {}", key, exc)
            continue
        channel_ideas = [
            RawIdea.from_video(video, harvested_at=date) for video in catalog.new_items(videos)
        ]
        if record_fn is not None:
            for idea in channel_ideas:
                record_fn(idea)
        catalog.upsert_videos(key, videos)
        ideas.extend(channel_ideas)
    return ideas


def run_video_insights(
    *,
    date: str,
    channels: dict[str, str] | None = None,
    catalog: VideoCatalog | None = None,
    insights_root: Path | None = None,
    limit: int | None = None,
    channel_videos_fn: ChannelVideosFn = channel_videos,
) -> VideoInsightsReport:
    """Harvest ①→tier ②→archive in one run (idempotent, cron-friendly).

    * ``channels`` defaults to every known channel in the catalog (see :func:`catalog_channels`);
      passing ``{key: handle_or_url}`` explicitly harvests only a subset or adds new channels.
    * Each channel does one ``channel_videos`` listing pull → catalog upsert (adds only new rows,
      returns the added set); when a single channel is rate-limited (``ScoutNetworkError``) it is
      **recorded in blocked and skipped**, and the rest are harvested as usual — in the same
      spirit as the graceful degradation of :func:`quant.scout.scout`, one failing source does
      not drag down the whole batch.
    * **Only the rows newly added by the upsert** go through :func:`video_digest` →
      :func:`save_insights` (idempotent by title, origin=``auto:video``, the same per-day store
      as arXiv/GitHub insights). History already in the catalog never lands in that day's
      insight file again — with the default ``limit=None`` full re-pull, save_insights' same-day
      idempotence cannot stop "every new date file being backfilled with the whole channel
      history" (qs-gg8, measured 2026-07-12: 4126 history rows bloated a 271-line file to
      37000+ lines), so dedup must follow the catalog. Likewise, when a new channel is ingested
      with ``scout-video --channel X --sync key``, its existing history goes straight into the
      catalog and is **not** back-filled into that day's insight file; new videos after that are
      tiered as usual.
    * **Per-channel immediate checkpoint** (the same philosophy as
      :func:`~quant.scout.video_store.harvest_transcripts`): digest + write-to-disk follow that
      channel's upsert immediately — the catalog is the source of truth for dedup and is
      persisted per channel immediately; if insights were written only after the whole loop
      finished, a mid-way crash (non-ScoutNetworkError) followed by a rerun would skip the new
      videos of already-harvested channels as "already known", and the insights would be lost
      permanently.
    """
    catalog = catalog or VideoCatalog()
    channels = channels if channels is not None else catalog_channels(catalog)

    blocked: list[str] = []
    fresh_items: list[
        VideoItem
    ] = []  # collect only the rows newly added by upsert; history is never passed down to digest
    tier_counts: dict[int, int] = {}
    paths: list[Path] = []
    for key, ref in channels.items():
        try:
            videos = channel_videos_fn(ref, limit=limit)
        except ScoutNetworkError as exc:
            logger.warning("video-insights: channel {} unavailable: {}", key, exc)
            blocked.append(key)
            continue
        new_items = catalog.upsert_videos(key, videos)
        if not new_items:
            continue
        fresh_items.extend(new_items)
        insights = video_digest(date, new_items)
        for ins in insights:
            tier_counts[ins.tier] = tier_counts.get(ins.tier, 0) + 1
        for p in save_insights(insights, root=insights_root):
            if p not in paths:
                paths.append(p)

    return VideoInsightsReport(
        date=date,
        channels_synced=len(channels) - len(blocked),
        new_videos=len(fresh_items),
        blocked=blocked,
        tier_counts=tier_counts,
        insight_paths=paths,
    )
