"""视频元数据目录库(catalog)+ 转录归档 + 断点续采。

用户裁定(2026-07-10):视频**元数据必须表化归档**,所有 URL 可点查;转录文本
落盘归档、目录行记录状态——海量爬取是目标,限流只能是「慢」,不能是「丢」。

存储形态(git-friendly,零 DB 依赖):

* ``<root>/catalog.csv`` — 一行一视频的主表(video_id 主键):频道、标题、URL、
  时长、播放量、``transcript_status``(pending/ok/unavailable)、语言、字符数。
  排序稳定(channel_key, video_id),diff 干净;DuckDB/pandas 都能直接查。
* ``<root>/transcripts/<video_id>.txt`` — 转录全文,一文件一视频。

``harvest_transcripts`` 是断点续采器:逐条取 pending → 走 ``video_transcript``
双通道链 → **每条立即 checkpoint**(进程被杀也不丢已采);遇 ScoutNetworkError
(整 IP 被限流)停批,下轮从断点继续。默认根:``research/video_scout/data``。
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
        """``upsert_videos`` 的只读预览:本批中目录尚未收录的行,不写盘。

        给「先持久化消费侧产出、再推进目录去重」的 checkpoint 场景用
        (见 ``video_pipeline.harvest_video_ideas``):先看清哪些是新行,消费侧
        落账后才 upsert——目录一旦推进,重跑就把这些行当"已知"跳过了。
        """
        known = set(self._df["video_id"])  # 本地副本,顺带吸收批内重复 video_id
        out: list[VideoItem] = []
        for v in videos:
            if not v.video_id or v.video_id in known:
                continue
            known.add(v.video_id)
            out.append(v)
        return out

    def upsert_videos(self, channel_key: str, videos: list[VideoItem]) -> list[VideoItem]:
        """Insert listing rows that aren't already known. Returns the NEW items only.

        返回值就是「本次真正新增」的集合——下游(如 ``run_video_insights``)只应
        把这些行送去分档归档;把全量拉取结果原样下传会在缺省 ``limit=None``
        时逐日回灌整段频道历史(qs-gg8 膨胀事故)。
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
        """Point query one video's row (the user-mandated 点查 path)."""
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
