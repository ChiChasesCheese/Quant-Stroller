"""Video metadata catalog + transcript archive + resumable harvesting.

User ruling (2026-07-10): video **metadata must be archived as a table**, with every URL
point-queryable; transcript text is archived to disk and the catalog row records the status —
bulk crawling is the goal, and rate limiting may only mean "slow", never "lost".

Storage shape (git-friendly, zero DB dependency):

* ``<root>/catalog.csv`` — the main table, one row per video (video_id primary key): channel,
  title, URL, duration, view count, ``transcript_status`` (pending/ok/unavailable), language,
  character count. Stable sort (channel_key, video_id), clean diffs; queryable directly with
  DuckDB/pandas.
* ``<root>/transcripts/<video_id>.txt`` — full transcript text, one file per video.

``harvest_transcripts`` is the resumable harvester: take pending rows one by one -> go through the
``video_transcript`` two-channel chain -> **checkpoint each one immediately** (already-harvested
rows are not lost if the process is killed); on ScoutNetworkError (the whole IP is rate-limited)
stop the batch and resume from the breakpoint next round. Default root: ``research/video_scout/data``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from quant.scout.models import VideoItem, VideoTranscript
from quant.scout.sources import ScoutNetworkError
from quant.scout.video import TranscriptUnavailableError, video_transcript

DEFAULT_CATALOG_ROOT = Path("research/video_scout/data")

_COLUMNS = [
    "video_id",
    "channel_key",
    "channel",
    "channel_id",
    "title",
    "url",
    "duration_s",
    "view_count",
    "transcript_status",
    "transcript_lang",
    "transcript_chars",
]


class VideoCatalog:
    """CSV-backed point-queryable catalog of every video we've seen."""

    def __init__(self, root: Path | str = DEFAULT_CATALOG_ROOT) -> None:
        self.root = Path(root)
        self.path = self.root / "catalog.csv"
        self.transcript_dir = self.root / "transcripts"
        if self.path.exists():
            self._df = pd.read_csv(self.path, dtype={"video_id": str}, keep_default_na=False)
        else:
            self._df = pd.DataFrame(columns=_COLUMNS)

    # ------------------------------------------------------------- write side

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        out = self._df.sort_values(["channel_key", "video_id"]).reset_index(drop=True)
        out.to_csv(self.path, index=False)
        self._df = out

    def new_items(self, videos: list[VideoItem]) -> list[VideoItem]:
        """Read-only preview of ``upsert_videos``: the rows in this batch not yet in the catalog; nothing is written.

        For the checkpoint scenario "persist the consumer-side output first, then advance the
        catalog dedup" (see ``video_pipeline.harvest_video_ideas``): see which rows are new first,
        and upsert only after the consumer side has written them to the ledger — once the catalog
        advances, a rerun would skip those rows as "already known".
        """
        known = set(
            self._df["video_id"]
        )  # local copy, which also absorbs duplicate video_ids within the batch
        out: list[VideoItem] = []
        for v in videos:
            if not v.video_id or v.video_id in known:
                continue
            known.add(v.video_id)
            out.append(v)
        return out

    def upsert_videos(self, channel_key: str, videos: list[VideoItem]) -> list[VideoItem]:
        """Insert listing rows that aren't already known. Returns the NEW items only.

        The return value is exactly "what is genuinely new this time" — downstream (such as
        ``run_video_insights``) should send only these rows to tiering/archiving; passing the
        full fetch result down as-is would re-flood the whole channel history day by day under the
        default ``limit=None`` (the qs-gg8 bloat incident).
        """
        new_items = self.new_items(videos)
        rows = [
            {
                "video_id": v.video_id,
                "channel_key": channel_key,
                "channel": v.channel,
                "channel_id": v.channel_id,
                "title": v.title,
                "url": v.url,
                "duration_s": v.duration_s if v.duration_s is not None else "",
                "view_count": v.view_count if v.view_count is not None else "",
                "transcript_status": "pending",
                "transcript_lang": "",
                "transcript_chars": "",
            }
            for v in new_items
        ]
        if rows:
            self._df = pd.concat([self._df, pd.DataFrame(rows)], ignore_index=True)
            self._save()
        return new_items

    def record_transcript(self, transcript: VideoTranscript) -> Path:
        """Archive one transcript's text and flip its row to ok."""
        self.transcript_dir.mkdir(parents=True, exist_ok=True)
        p = self.transcript_dir / f"{transcript.video_id}.txt"
        p.write_text(transcript.text)
        m = self._df["video_id"] == transcript.video_id
        self._df.loc[m, "transcript_status"] = "ok"
        self._df.loc[m, "transcript_lang"] = transcript.language
        self._df.loc[m, "transcript_chars"] = len(transcript.text)
        self._save()
        return p

    def mark_unavailable(self, video_id: str) -> None:
        self._df.loc[self._df["video_id"] == video_id, "transcript_status"] = "unavailable"
        self._save()

    # -------------------------------------------------------------- read side

    def frame(self) -> pd.DataFrame:
        return self._df.copy()

    def get(self, video_id: str) -> dict[str, Any] | None:
        """Point query one video's row (the user-mandated point-query path)."""
        rows = self._df[self._df["video_id"] == video_id]
        if rows.empty:
            return None
        return dict(rows.iloc[0])

    def transcript_text(self, video_id: str) -> str | None:
        p = self.transcript_dir / f"{video_id}.txt"
        return p.read_text() if p.exists() else None

    def pending(self, channel_key: str | None = None) -> list[dict[str, Any]]:
        df = self._df[self._df["transcript_status"] == "pending"]
        if channel_key is not None:
            df = df[df["channel_key"] == channel_key]
        return [dict(r) for _, r in df.iterrows()]

    def summary(self) -> pd.DataFrame:
        """Per-channel counts by transcript status — the harvest progress board."""
        if self._df.empty:
            return pd.DataFrame()
        return (
            self._df.groupby(["channel_key", "transcript_status"])
            .size()
            .unstack(fill_value=0)
            .reset_index()
        )


def harvest_transcripts(
    catalog: VideoCatalog,
    *,
    channel_key: str | None = None,
    limit: int | None = None,
    sleep_s: float = 4.0,
    transcript_fn: Callable[..., VideoTranscript] | None = None,
) -> dict[str, int]:
    """Checkpointed batch harvest of pending transcripts.

    Each fetched transcript is persisted immediately; a ScoutNetworkError
    (IP-level throttle) aborts the batch — already-harvested rows stay ok and
    the next run resumes from the remaining pending set.
    """
    todo = catalog.pending(channel_key=channel_key)
    if limit is not None:
        todo = todo[: int(limit)]
    stats = {"ok": 0, "unavailable": 0, "blocked": 0, "remaining": 0}
    fn: Callable[..., VideoTranscript] = transcript_fn or video_transcript
    for i, row in enumerate(todo):
        vid = str(row["video_id"])
        try:
            tr = fn(vid)
        except TranscriptUnavailableError:
            catalog.mark_unavailable(vid)
            stats["unavailable"] += 1
            continue
        except ScoutNetworkError:
            stats["blocked"] += 1
            break
        catalog.record_transcript(tr)
        stats["ok"] += 1
        if sleep_s > 0 and i < len(todo) - 1:
            time.sleep(sleep_s)
    stats["remaining"] = len(catalog.pending(channel_key=channel_key))
    return stats
