"""Spec for quant.scout.video_pipeline -- cron-friendly automatic entry point for the video source
(harvest -> tier -> archive).

Same intent as the arXiv/GitHub daily_digest: one call refreshes the channel catalog and sorts new
video metadata into six tiers within the same per-day insights store (origin=auto:video). It is
idempotent, rate-limiting on one channel does not sink the whole batch, and the channel list is
derived from the catalog itself by default -- so a scheduled Routine calls a single function to
keep the video source in sync.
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
        # One high tier (hits "microcap" = capacity-corner tier1), one in formula space (tier3)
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
    # v1 hits the capacity corner (tier1); v2 has no hit and lands in formula space (tier3)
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
    """A channel catalog whose record_fn crashed must not advance -- otherwise a rerun skips it as
    "known" and the lead is lost forever.

    Same invariant as run_video_insights's per-channel checkpoint: the consumer-side ledger write
    (record_fn) must come **before** that channel's upsert; if the catalog advances first and
    record then crashes, the video can never leave the funnel.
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
    # Channel a: ledgered and in the catalog; channel b: the catalog must not have it
    # -> a retry re-harvests
    assert set(VideoCatalog(tmp_path / "cat").frame()["video_id"]) == {"a1"}
    assert {row["title"] for row in triage_queue(root=ideas_root)} == {"Channel A microcap idea"}

    # After the fix, rerun: only b's one row is added, a is not duplicated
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
    # Second rerun on the same day: no new catalog rows; insights are idempotent by title, no dups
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
    """qs-gg8 regression: with the default limit=None full re-pull, history already in the catalog
    must never land in the day's insights file again.

    Incident shape (2026-07-12): the routine pulled full channel history every day, and
    save_insights is idempotent by title only within the same day's file, so every new date file
    was flooded with 4126 historical rows. After the fix the digest consumes only the rows that
    upsert newly added -- a rerun the next day adds zero.
    """
    catalog = VideoCatalog(tmp_path / "cat")
    root = tmp_path / "insights"

    history = [_item(f"v{i:03d}", f"Old momentum lecture {i}") for i in range(50)]

    def fake(ref: str, *, limit: int | None = None) -> list[VideoItem]:
        return history  # simulates the default limit=None: every call pulls the same full history

    run_video_insights(
        date="2026-07-11",
        channels={"c": "@c"},
        catalog=catalog,
        insights_root=root,
        channel_videos_fn=fake,
    )
    assert len(load_insights(root=root)) == 50  # first harvest: history enters once

    # Next-day routine rerun: the catalog knows all history -> zero new rows in the day file,
    # store does not grow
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
    """Full re-pull + one genuinely new video: the day's insights get only that one; history is not
    backfilled with it."""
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
    """Per-channel immediate checkpoint (same philosophy as harvest_transcripts): a mid-run crash
    does not lose already-harvested insights.

    The catalog upsert hits disk immediately per channel; if insights waited until the whole loop
    ended, a rerun after a non-ScoutNetworkError crash would skip the earlier channels' new videos
    as "known" -- and their insights would be lost forever.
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
    # Channel a was already upserted before the crash: its insights must already be on disk,
    # not wait for the round to end
    day = load_insights(root=root, date="2026-07-12")
    assert list(day["title"]) == ["Channel A microcap idea"]

    # After the fix, rerun: only b's one row is added, a is not duplicated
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
    # Default channels=None -> derived from the catalog, re-harvest URLs built from channel_id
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
