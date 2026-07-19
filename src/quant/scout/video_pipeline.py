"""视频 scout 的 cron 友好自动入口(采集①→分档②→归档,一次调用跑完)。

``quant insights`` 把 arXiv/GitHub 两条源的「live scout → 六档分类 → 按日归档」
合成一个幂等命令;视频那条(``quant.scout.video`` + ``insights.video_digest``)
的自动步骤此前散在 ``scout-video --sync`` / 手动 digest 里,没有对应的单入口。
本模块补齐它:``run_video_insights`` 刷新目录、把新视频元数据分档进同一
``research/insights/items/<insight_id>.json`` 存储(origin=``auto:video``),让一个定时
Routine 只调一个函数就能保持视频源和 arXiv/GitHub 源同步。

分工不变(见 ``research/video_scout/README.md``):这里只做**元数据级粗筛**
(步骤①②,永远只是标题党 vs 干货的初分),真正读转录全文的蒸馏(③)+ 落地
路由(④:experiment / backlog / curated insight)仍是 agent 的活,自动化不碰。

频道清单默认**从目录自身派生**(catalog 里已见过的每个频道按 channel_id 重采),
所以扩频道 = 用 ``scout-video --channel X --sync key`` 收录一次,此后 Routine
自动带上它——目录即唯一出处,无需另开配置文件。``channels=`` 可显式覆盖。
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
    """一次 ``run_video_insights`` 的结果:采了几个频道、几条新视频、几条洞见。"""

    date: str
    channels_synced: int
    new_videos: int
    blocked: list[str]  # 被限流/不可达的 channel_key
    tier_counts: dict[int, int]  # tier -> 洞见条数(本次分档产出)
    insight_paths: list[Path]

    def summary_line(self) -> str:
        blocked = f", blocked={self.blocked}" if self.blocked else ""
        t = self.tier_counts
        path = self.insight_paths[0] if self.insight_paths else "(无新条目)"
        return (
            f"video-insights[{self.date}]: {self.channels_synced} 频道刷新, "
            f"{self.new_videos} 条新视频, 洞见 tier1={t.get(1, 0)} tier2={t.get(2, 0)} "
            f"tier3(公式存档)={t.get(3, 0)}{blocked} -> {path}"
        )


def catalog_channels(catalog: VideoCatalog) -> dict[str, str]:
    """目录里每个频道 -> 其 channel 页 URL(按 channel_id 稳定重采)。

    channel_id 比 @handle 稳定(改名不影响),且目录里一定有。空目录返回空 dict。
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

    **每频道即时 checkpoint**(与 :func:`run_video_insights` 同一不变量):传入
    ``record_fn``(如 ``triage.record_raw_idea``)时,该频道的新想法先经它落盘、
    **再** upsert 目录。目录是去重的事实来源;若先推进目录、消费侧落账等全循环
    结束才做,中途崩溃后重跑会把这些视频当"已知"跳过——线索永久丢失。
    ``record_fn`` 抛错时该频道目录不推进,重试自然重采。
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
    """采集①→分档②→归档一次跑完(幂等,cron 友好)。

    * ``channels`` 缺省 = 目录里所有已知频道(见 :func:`catalog_channels`);显式传
      ``{key: handle_or_url}`` 可只采子集或加新频道。
    * 每个频道一次 ``channel_videos`` 拉列表 → 目录 upsert(只加新行,返回新增集);
      单频道被限流(``ScoutNetworkError``)时**记进 blocked 并跳过**,其余照采——
      与 :func:`quant.scout.scout` 的优雅降级同旨,一个源挂不拖垮整批。
    * **只有 upsert 的新增行**过 :func:`video_digest` → :func:`save_insights`(按标题
      幂等,origin=``auto:video``,与 arXiv/GitHub 洞见同一按日存储)。已入目录的
      历史绝不再落当日洞见文件——缺省 ``limit=None`` 全量重拉时,save_insights 的
      同日幂等挡不住「每个新日期文件被整段频道历史回灌」(qs-gg8,2026-07-12
      实测 4126 条历史把 271 行文件灌到 37000+ 行),去重必须以目录为准。同理,
      用 ``scout-video --channel X --sync key`` 收录新频道时,存量历史直接入目录、
      **不**补进当日洞见文件;此后的新视频照常分档。
    * **每频道即时 checkpoint**(与 :func:`~quant.scout.video_store.harvest_transcripts`
      同哲学):digest+落盘跟在该频道 upsert 之后立刻做——目录是去重的事实来源且
      每频道即时持久化,若洞见等全循环结束才写,中途崩溃(非 ScoutNetworkError)
      后重跑会把先采频道的新视频当"已知"跳过,洞见永久丢失。
    """
    catalog = catalog or VideoCatalog()
    channels = channels if channels is not None else catalog_channels(catalog)

    blocked: list[str] = []
    fresh_items: list[VideoItem] = []  # 只收 upsert 的新增行,历史绝不下传 digest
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
