"""Spec for quant.scout.video_pipeline — 视频源的 cron 友好自动入口(采集→分档→归档)。

和 arXiv/GitHub 的 daily_digest 同旨:一次调用刷新频道目录、把新视频元数据按六档
分类进同一按日洞见存储(origin=auto:video),幂等、单频道限流不拖垮整批、频道清单
默认从目录自身派生——让一个定时 Routine 只调一个函数就保持视频源同步。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.scout.insights import load_insights
from quant.scout.models import VideoItem
from quant.scout.sources import ScoutNetworkError
from quant.scout.triage import RawIdea, record_raw_idea, triage_queue
from quant.scout.video_pipeline import (
    catalog_channels,
    harvest_video_ideas,
    run_video_insights,
)
from quant.scout.video_store import VideoCatalog


def _item(vid: str, title: str = "T", channel_id: str = "cid", desc: str = "") -> VideoItem:
    return VideoItem(
        video_id=vid,
        title=title,
        url=f"https://youtu.be/{vid}",
        channel="C",
        channel_id=channel_id,
        duration_s=60,
        view_count=5,
        description=desc,
    )


def test_run_syncs_channel_and_digests_to_insights(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"

    def fake_channel_videos(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        # 一条高 tier(命中「microcap」= 容量角落 tier1),一条落公式空间(tier3)
        return [
            _item("v1", "Trading microcap illiquid names", desc="small-cap edge"),
            _item("v2", "A new momentum factor transform"),
        ]

    report = run_video_insights(
        date="2026-07-11",
        channels={"quantpy": "@QuantPy"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake_channel_videos,
    )

    assert report.channels_synced == 1
    assert report.new_videos == 2
    assert report.blocked == []
    # v1 命中容量角落(tier1),v2 无命中落公式空间(tier3)
    assert report.tier_counts.get(1) == 1
    assert report.tier_counts.get(3) == 1

    df = load_insights(root=root)
    assert set(df["origin"]) == {"auto:video"}
    assert {"v1", "v2"} <= {url.rsplit("/", 1)[-1] for url in df["source"]}


def test_harvest_video_ideas_records_only_new_videos_for_triage(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")
    ideas_root = tmp_path / "ideas"

    def fake_channel_videos(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        assert ref == "@QuantPy"
        assert limit == 2
        return [
            _item("v1", "Walk-forward validation for alpha research", desc="purged CV"),
            _item("v2", "Trading illiquid microcap names", desc="capacity niche"),
        ]

    ideas = harvest_video_ideas(
        date="2026-07-17",
        channels={"quantpy": "@QuantPy"},
        catalog=catalog,
        limit=2,
        channel_videos_fn=fake_channel_videos,
    )
    for idea in ideas:
        record_raw_idea(idea, root=ideas_root)

    queue = triage_queue(root=ideas_root)
    assert [idea.source for idea in ideas] == ["video", "video"]
    assert {row["source"] for row in queue} == {"video"}
    assert {row["title"] for row in queue} == {
        "Walk-forward validation for alpha research",
        "Trading illiquid microcap names",
    }

    # Re-harvesting the same catalog listings does not refill history into triage.
    assert (
        harvest_video_ideas(
            date="2026-07-18",
            channels={"quantpy": "@QuantPy"},
            catalog=catalog,
            limit=2,
            channel_videos_fn=fake_channel_videos,
        )
        == []
    )


def test_harvest_record_fn_checkpoints_before_catalog_advances(tmp_path: Path) -> None:
    """record_fn 崩溃的频道目录不得推进——否则重跑当"已知"跳过,线索永久丢失。

    与 run_video_insights 的每频道 checkpoint 同一不变量:消费侧落账(record_fn)
    必须在该频道 upsert **之前**;先推进目录、record 才崩,视频就永远出不了漏斗。
    """
    catalog = VideoCatalog(tmp_path / "cat")
    ideas_root = tmp_path / "ideas"
    crash = True

    def record_fn(idea: RawIdea) -> None:
        if crash and idea.title.startswith("Channel B"):
            raise RuntimeError("disk full mid-record")
        record_raw_idea(idea, root=ideas_root)

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        if ref == "@a":
            return [_item("a1", "Channel A microcap idea")]
        return [_item("b1", "Channel B momentum idea")]

    with pytest.raises(RuntimeError):
        harvest_video_ideas(
            date="2026-07-18",
            channels={"a": "@a", "b": "@b"},
            catalog=catalog,
            channel_videos_fn=fake,
            record_fn=record_fn,
        )
    # a 频道:已落账且已入目录;b 频道:目录必须没有它 -> 重试会重采
    assert set(VideoCatalog(tmp_path / "cat").frame()["video_id"]) == {"a1"}
    assert {row["title"] for row in triage_queue(root=ideas_root)} == {"Channel A microcap idea"}

    # 修好后重跑:只补 b 的一条,a 不重复
    crash = False
    ideas = harvest_video_ideas(
        date="2026-07-18",
        channels={"a": "@a", "b": "@b"},
        catalog=catalog,
        channel_videos_fn=fake,
        record_fn=record_fn,
    )
    assert [idea.title for idea in ideas] == ["Channel B momentum idea"]
    assert {row["title"] for row in triage_queue(root=ideas_root)} == {
        "Channel A microcap idea",
        "Channel B momentum idea",
    }


def test_harvest_video_ideas_soft_fails_blocked_channel(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")

    def fake_channel_videos(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        if ref == "@blocked":
            raise ScoutNetworkError("youtube throttled")
        return [_item("ok1", "Working channel microcap idea")]

    ideas = harvest_video_ideas(
        date="2026-07-17",
        channels={"blocked": "@blocked", "good": "@good"},
        catalog=catalog,
        channel_videos_fn=fake_channel_videos,
    )

    assert [idea.title for idea in ideas] == ["Working channel microcap idea"]
    assert [idea.source for idea in ideas] == ["video"]


def test_run_is_idempotent_by_title(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        return [_item("v1", "Same Title")]

    run_video_insights(
        date="2026-07-11",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    # 第二次同一天重跑:目录无新行,洞见按标题幂等,不重复
    report2 = run_video_insights(
        date="2026-07-11",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert report2.new_videos == 0
    df = load_insights(root=root)
    assert len(df) == 1


def test_rerun_on_new_date_does_not_refill_history(tmp_path: Path) -> None:
    """qs-gg8 回归:缺省 limit=None 全量重拉时,已入目录的历史绝不再落当日洞见文件。

    事故形态(2026-07-12):routine 每天全量拉频道历史,save_insights 只在同日
    文件内按标题幂等,于是每个新日期文件都被 4126 条历史灌爆。修复后 digest 只
    吃 upsert 的新增行——次日重跑零新增。
    """
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"

    history = [_item(f"v{i:03d}", f"Old momentum lecture {i}") for i in range(50)]

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        return history  # 模拟缺省 limit=None:每次都拉到同一批全量历史

    run_video_insights(
        date="2026-07-11",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert len(load_insights(root=root)) == 50  # 首采:历史入库一次

    # 次日 routine 重跑:目录已知全部历史 -> 当日文件零新增、全库不膨胀
    report2 = run_video_insights(
        date="2026-07-12",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert report2.new_videos == 0
    assert report2.tier_counts == {}
    assert load_insights(root=root, date="2026-07-12").empty
    assert len(load_insights(root=root)) == 50


def test_rerun_with_one_new_video_lands_only_that_one(tmp_path: Path) -> None:
    """全量重拉 + 一条真新视频:当日洞见只落那一条,历史不跟着回灌。"""
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"
    history = [_item(f"v{i:03d}", f"Old momentum lecture {i}") for i in range(10)]
    batch = list(history)

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        return batch

    run_video_insights(
        date="2026-07-11",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    batch.append(_item("fresh", "Brand new microcap idea"))
    report2 = run_video_insights(
        date="2026-07-12",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert report2.new_videos == 1
    day2 = load_insights(root=root, date="2026-07-12")
    assert len(day2) == 1
    assert day2.iloc[0]["title"] == "Brand new microcap idea"


def test_mid_batch_crash_does_not_lose_earlier_channels_insights(tmp_path: Path) -> None:
    """每频道即时 checkpoint(与 harvest_transcripts 同哲学):中途崩溃不丢已采洞见。

    catalog upsert 每频道即时落盘;若洞见要等全循环结束才写,非 ScoutNetworkError
    崩溃后重跑会把先采频道的新视频当"已知"跳过——它们的洞见就永远丢了。
    """
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"
    crash = True

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        if ref == "@b" and crash:
            raise RuntimeError("yt-dlp exploded mid-batch")
        if ref == "@a":
            return [_item("a1", "Channel A microcap idea")]
        return [_item("b1", "Channel B momentum idea")]

    with pytest.raises(RuntimeError):
        run_video_insights(
            date="2026-07-12",
            channels={"a": "@a", "b": "@b"},
            catalog=catalog,
            insights_root=root,
            channel_videos_fn=fake,
        )
    # a 频道在崩溃前已 upsert:它的洞见必须已经落盘,不能等整轮结束
    day = load_insights(root=root, date="2026-07-12")
    assert list(day["title"]) == ["Channel A microcap idea"]

    # 修好后重跑:只补 b 的一条,a 不重复
    crash = False
    report = run_video_insights(
        date="2026-07-12",
        channels={"a": "@a", "b": "@b"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert report.new_videos == 1
    day = load_insights(root=root, date="2026-07-12")
    assert sorted(day["title"]) == ["Channel A microcap idea", "Channel B momentum idea"]


def test_blocked_channel_does_not_abort_batch(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        if ref == "@blocked":
            raise ScoutNetworkError("throttled by youtube")
        return [_item("ok1", "Working channel video")]

    report = run_video_insights(
        date="2026-07-11",
        channels={"blocked": "@blocked", "good": "@good"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert report.blocked == ["blocked"]
    assert report.channels_synced == 1
    assert report.new_videos == 1


def test_channels_default_to_catalog(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")
    catalog.upsert_videos("quantpy", [_item("seed", channel_id="UCabc")])
    # 缺省 channels=None -> 从目录派生,按 channel_id 建重采 URL
    derived = catalog_channels(catalog)
    assert derived == {"quantpy": "https://www.youtube.com/channel/UCabc"}

    seen: list[str] = []

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        seen.append(ref)
        return []

    run_video_insights(
        date="2026-07-11",
        catalog=catalog,
        insights_root=tmp_path / "i",
        channel_videos_fn=fake,
    )
    assert seen == ["https://www.youtube.com/channel/UCabc"]


def test_empty_catalog_yields_no_channels(tmp_path: Path) -> None:
    catalog = VideoCatalog(tmp_path / "cat")
    assert catalog_channels(catalog) == {}
    report = run_video_insights(
        date="2026-07-11",
        catalog=catalog,
        insights_root=tmp_path / "i",
        channel_videos_fn=lambda ref, *, limit=None: [],
    )
    assert report.channels_synced == 0
    assert report.new_videos == 0
