"""qs-lve.11 — tick → bar aggregation (time / tick / volume bars).

Output must be the CANONICAL bars contract (``[ts, open, high, low, close, volume]``,
UTC, ascending) so minute/second bars feed the same downstream as historical bars.
Causality: a still-forming bar is never emitted as complete (``drop_partial``).
Hermetic — pure frames in, frames out.

qs-uupk: ``ts`` is the bar's CLOSE — the bucket's completion instant, interval
``(start, end]`` -- per CONTEXT.md "bar timestamp" / ``quant.data.base.DataSource.fetch_bars``.
An earlier revision stamped ``ts`` at the bucket's START ("left-labelled"), which
contradicted that repo-wide convention; the assertions below pin the corrected
(close-time) behavior, not the old one.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from quant.data.tick.aggregate import BAR_COLS, tick_bars, time_bars, volume_bars


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _ticks() -> pd.DataFrame:
    # 14:30:00-14:30:02 -> minute bar 14:30; 14:31:00-14:31:01 -> minute bar 14:31
    return pd.DataFrame(
        {
            "ts": [
                _ts("2024-01-02 14:30:00"),
                _ts("2024-01-02 14:30:01"),
                _ts("2024-01-02 14:30:02"),
                _ts("2024-01-02 14:31:00"),
                _ts("2024-01-02 14:31:01"),
            ],
            "price": [100.0, 101.0, 99.0, 102.0, 103.0],
            "size": [1.0, 2.0, 3.0, 4.0, 5.0],
            "side": ["B", "S", "B", "B", "S"],
        }
    )


# ------------------------------------------------------------------ schema
def test_output_matches_canonical_bar_contract() -> None:
    bars = time_bars(_ticks(), "1min", drop_partial=False)
    assert list(bars.columns) == BAR_COLS
    assert str(bars["ts"].dt.tz) == "UTC"
    assert bars["ts"].is_monotonic_increasing


def test_empty_ticks_give_empty_canonical_frame() -> None:
    empty = pd.DataFrame(columns=["ts", "price", "size", "side"])
    for out in (
        time_bars(empty, "1min"),
        tick_bars(empty, 2),
        volume_bars(empty, 10.0),
    ):
        assert list(out.columns) == BAR_COLS
        assert out.empty


# ------------------------------------------------------------------ time bars
def test_time_bars_ohlcv_values() -> None:
    bars = time_bars(_ticks(), "1min", drop_partial=False)
    assert len(bars) == 2
    first = bars.iloc[0]
    assert first["ts"] == _ts("2024-01-02 14:31:00")  # close-time = bucket end (14:30 + 1min)
    assert first["open"] == 100.0
    assert first["high"] == 101.0
    assert first["low"] == 99.0
    assert first["close"] == 99.0
    assert first["volume"] == 6.0  # 1+2+3
    second = bars.iloc[1]
    assert second["open"] == 102.0
    assert second["close"] == 103.0
    assert second["volume"] == 9.0


def test_time_bars_second_resolution() -> None:
    bars = time_bars(_ticks(), "1s", drop_partial=False)
    # five ticks at five distinct seconds -> five 1s bars
    assert len(bars) == 5
    assert bars["volume"].tolist() == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_time_bars_skips_empty_intervals_no_synthetic_bars() -> None:
    """No trades in an interval = no bar (never fabricate a flat synthetic bar)."""
    t = _ticks()
    t.loc[len(t)] = [_ts("2024-01-02 14:35:00"), 105.0, 1.0, "B"]
    bars = time_bars(t, "1min", drop_partial=False)
    # buckets 14:30, 14:31, 14:35 close at 14:31, 14:32, 14:36 — the silent
    # 14:32-14:34 minutes are absent
    assert bars["ts"].tolist() == [
        _ts("2024-01-02 14:31:00"),
        _ts("2024-01-02 14:32:00"),
        _ts("2024-01-02 14:36:00"),
    ]


def test_time_bars_drop_partial_drops_still_forming_last_bar() -> None:
    """Causality: the final interval is still forming unless ticks reach its end,
    so by default it is NOT emitted as a complete bar."""
    full = time_bars(_ticks(), "1min", drop_partial=False)
    dropped = time_bars(_ticks(), "1min")  # drop_partial=True is the default
    assert len(full) == 2
    assert len(dropped) == 1
    assert dropped["ts"].tolist() == [_ts("2024-01-02 14:31:00")]  # 14:30 bucket's close


def test_time_bars_sorts_unsorted_input() -> None:
    shuffled = _ticks().iloc[::-1].reset_index(drop=True)
    bars = time_bars(shuffled, "1min", drop_partial=False)
    assert bars["ts"].is_monotonic_increasing
    assert bars.iloc[0]["open"] == 100.0  # earliest tick opens the first bar


# ------------------------------------------------------------------ qs-l8e2: arbitrary every
# ``freq`` is no longer limited to the two cadence-ladder literals ("1min"/"1s",
# ``cadence.py``'s ``_BAR_FREQ`` table) -- it accepts a ``pd.Timedelta`` or plain
# ``datetime.timedelta`` of ANY width directly, matching the shape a future
# ``PeriodicMoment(every=Δ)`` (ADR-0011, not yet landed) will hand in without a string
# round-trip. ``str`` offset aliases keep working unchanged (every case above uses them).
def test_time_bars_accepts_pd_timedelta_freq_equivalent_to_str() -> None:
    str_bars = time_bars(_ticks(), "1min", drop_partial=False)
    td_bars = time_bars(_ticks(), pd.Timedelta(minutes=1), drop_partial=False)
    pd.testing.assert_frame_equal(str_bars, td_bars)


def test_time_bars_accepts_stdlib_timedelta_freq_equivalent_to_str() -> None:
    str_bars = time_bars(_ticks(), "1min", drop_partial=False)
    td_bars = time_bars(_ticks(), dt.timedelta(minutes=1), drop_partial=False)
    pd.testing.assert_frame_equal(str_bars, td_bars)


def test_time_bars_accepts_a_width_not_on_the_cadence_ladder() -> None:
    """90 seconds is neither "1min" nor "1s" -- the two literals ``cadence.py``'s
    ``_BAR_FREQ`` table exposes today; this is exactly the "every N" shape qs-uci7's
    finding said the old fixed ladder could not express."""
    t = _ticks()
    t.loc[len(t)] = [pd.Timestamp("2024-01-02 14:32:05", tz="UTC"), 104.0, 1.0, "B"]
    bars = time_bars(t, pd.Timedelta(seconds=90), drop_partial=False)
    # 90s buckets floor from epoch to 14:30:00 -> first bucket [14:30:00,14:31:30) covers
    # all five original ticks (14:30:00..14:31:01); the appended 14:32:05 tick falls in the
    # next bucket, [14:31:30,14:33:00) -- alone in its own bar.
    assert bars["ts"].tolist() == [
        pd.Timestamp("2024-01-02 14:31:30", tz="UTC"),
        pd.Timestamp("2024-01-02 14:33:00", tz="UTC"),
    ]
    assert bars["volume"].tolist() == [15.0, 1.0]


# ------------------------------------------------------------------ tick bars
def test_tick_bars_group_every_n_ticks() -> None:
    bars = tick_bars(_ticks(), 2)
    # 5 ticks / 2 -> two complete bars; the 5th tick is a partial bucket -> dropped
    assert len(bars) == 2
    assert bars.iloc[0]["open"] == 100.0
    assert bars.iloc[0]["close"] == 101.0
    assert bars.iloc[0]["volume"] == 3.0
    assert bars.iloc[1]["open"] == 99.0
    assert bars.iloc[1]["close"] == 102.0
    # bar ts = timestamp of the bucket's LAST (closing) tick — count-clocked buckets have
    # no wall-clock boundary, so completion IS the arrival of that tick.
    assert bars.iloc[0]["ts"] == _ts("2024-01-02 14:30:01")


def test_tick_bars_keeps_partial_when_asked() -> None:
    bars = tick_bars(_ticks(), 2, drop_partial=False)
    assert len(bars) == 3
    assert bars.iloc[2]["volume"] == 5.0  # the lone trailing tick


# ------------------------------------------------------------------ volume bars
def test_volume_bars_close_when_threshold_reached() -> None:
    # sizes 1,2,3,4,5; threshold 5 -> bucket1 = 1+2+3 (>=5 at the 3rd tick),
    # bucket2 = 4+5 (>=5 at the 5th tick)
    bars = volume_bars(_ticks(), 5.0)
    assert len(bars) == 2
    assert bars.iloc[0]["volume"] == 6.0
    assert bars.iloc[0]["open"] == 100.0
    assert bars.iloc[0]["close"] == 99.0
    # bar ts = the tick that crossed the threshold (closing tick), not the first.
    assert bars.iloc[0]["ts"] == _ts("2024-01-02 14:30:02")
    assert bars.iloc[1]["volume"] == 9.0
    assert bars.iloc[1]["ts"] == _ts("2024-01-02 14:31:01")


def test_volume_bars_drops_unfinished_bucket() -> None:
    # threshold 100 is never reached -> no complete bar at all
    assert volume_bars(_ticks(), 100.0).empty
    kept = volume_bars(_ticks(), 100.0, drop_partial=False)
    assert len(kept) == 1
    assert kept.iloc[0]["volume"] == 15.0


# ------------------------------------------------------------------ qs-uupk guard
# Canary in the style of tests/data/test_bar_timestamp_convention.py and
# tests/backtest/test_bar_timestamp_convention.py (qs-6gv8): pin that every aggregator's
# ``ts`` is the bucket's CLOSE — never its open — so the convention cannot silently
# regress back to left-labelling.
def test_time_bars_ts_is_close_never_open() -> None:
    bars = time_bars(_ticks(), "1min", drop_partial=False)
    bucket_open = _ts("2024-01-02 14:30:00")
    bucket_close = _ts("2024-01-02 14:31:00")
    assert bars.iloc[0]["ts"] == bucket_close
    assert bars.iloc[0]["ts"] != bucket_open


def test_tick_bars_ts_is_close_never_open() -> None:
    bars = tick_bars(_ticks(), 2)
    group_open = _ts("2024-01-02 14:30:00")  # first tick in the bucket
    group_close = _ts("2024-01-02 14:30:01")  # tick that completed the bucket
    assert bars.iloc[0]["ts"] == group_close
    assert bars.iloc[0]["ts"] != group_open


def test_volume_bars_ts_is_close_never_open() -> None:
    bars = volume_bars(_ticks(), 5.0)
    group_open = _ts("2024-01-02 14:30:00")  # first tick in the bucket
    group_close = _ts("2024-01-02 14:30:02")  # tick that crossed the threshold
    assert bars.iloc[0]["ts"] == group_close
    assert bars.iloc[0]["ts"] != group_open
