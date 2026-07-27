"""Normalized live L1 event family (qs-lve.10) — schema contract with TICK_COLS/LOB_COLS.

The point of these tests: a batch of live events converts to the *existing* canonical
tick/LOB frames with **no second schema**. If someone adds a field to
``quant.data.tick.base`` and forgets the feed, the round-trip assertions here break.
"""

from __future__ import annotations

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.feed.events import (
    DroppedEvent,
    DropReason,
    FeedGap,
    GapReason,
    QuoteTick,
    TradeTick,
    quotes_from_frame,
    quotes_to_frame,
    trades_from_frame,
    trades_to_frame,
)
from quant.data.tick.base import LOB_COLS, TICK_COLS, empty_lob, empty_ticks

AAPL = Symbol.parse("us.stock.AAPL")


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _tick_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [_ts("2024-01-02 14:30:00"), _ts("2024-01-02 14:30:01")],
            "price": [100.0, 100.1],
            "size": [10.0, 5.0],
            "side": ["B", "S"],
        }
    )


def _lob_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [_ts("2024-01-02 14:30:00"), _ts("2024-01-02 14:30:01")],
            "bid_px": [99.9, 100.0],
            "bid_sz": [100.0, 80.0],
            "ask_px": [100.1, 100.2],
            "ask_sz": [90.0, 70.0],
        }
    )


def test_trade_events_round_trip_tick_cols() -> None:
    frame = _tick_frame()
    events = trades_from_frame(AAPL, frame)
    assert [e.symbol for e in events] == [AAPL, AAPL]
    out = trades_to_frame(events)
    assert list(out.columns) == TICK_COLS
    pd.testing.assert_frame_equal(out, frame)


def test_quote_events_round_trip_lob_cols() -> None:
    frame = _lob_frame()
    events = quotes_from_frame(AAPL, frame)
    out = quotes_to_frame(events)
    assert list(out.columns) == LOB_COLS
    pd.testing.assert_frame_equal(out, frame)


def test_empty_batches_use_canonical_empty_frames() -> None:
    assert list(trades_to_frame([]).columns) == list(empty_ticks().columns)
    assert list(quotes_to_frame([]).columns) == list(empty_lob().columns)
    assert trades_to_frame([]).empty
    assert quotes_to_frame([]).empty


def test_frame_columns_are_the_tick_seam_not_a_second_schema() -> None:
    # Guard against schema drift: the converters must read the shared constants.
    frame = trades_to_frame(trades_from_frame(AAPL, _tick_frame()))
    assert list(frame.columns) == TICK_COLS
    quotes = quotes_to_frame(quotes_from_frame(AAPL, _lob_frame()))
    assert list(quotes.columns) == LOB_COLS


def test_venue_time_and_local_receive_time_are_separate() -> None:
    ev = TradeTick(
        symbol=AAPL,
        ts=_ts("2024-01-02 14:30:00"),
        price=100.0,
        size=1.0,
        side="B",
        recv_ts=_ts("2024-01-02 14:30:00.250"),
    )
    assert ev.ts != ev.recv_ts
    assert ev.skew_sec == pytest.approx(0.25)
    # freshness clock = local receive time when the transport recorded one
    assert ev.clock_ts == ev.recv_ts


def test_missing_receive_time_is_unknown_not_fabricated() -> None:
    """Recorded replay has no local receive clock — we say so instead of inventing one."""
    ev = TradeTick(symbol=AAPL, ts=_ts("2024-01-02 14:30:00"), price=100.0, size=1.0, side="B")
    assert ev.recv_ts is None
    assert ev.skew_sec is None
    assert ev.clock_ts == ev.ts  # documented fallback, flagged by skew_sec is None


def test_quote_mid_requires_two_sided_book() -> None:
    q = QuoteTick(
        symbol=AAPL,
        ts=_ts("2024-01-02 14:30:00"),
        bid_px=99.0,
        bid_sz=10.0,
        ask_px=101.0,
        ask_sz=12.0,
    )
    assert q.mid == pytest.approx(100.0)
    assert q.spread == pytest.approx(2.0)
    one_sided = QuoteTick(
        symbol=AAPL,
        ts=_ts("2024-01-02 14:30:00"),
        bid_px=float("nan"),
        bid_sz=0.0,
        ask_px=101.0,
        ask_sz=12.0,
    )
    assert one_sided.mid is None  # never fabricate a price from half a book


def test_events_are_frozen_and_utc() -> None:
    ev = TradeTick(symbol=AAPL, ts=_ts("2024-01-02 14:30:00"), price=1.0, size=1.0, side="B")
    with pytest.raises(AttributeError):
        ev.price = 2.0  # type: ignore[misc]
    naive = TradeTick(
        symbol=AAPL, ts=pd.Timestamp("2024-01-02 14:30:00"), price=1.0, size=1.0, side="B"
    )
    assert naive.ts.tzinfo is not None  # normalized to UTC on construction


def test_gap_and_drop_records_are_data_not_log_lines() -> None:
    gap = FeedGap(
        symbol=AAPL,
        reason=GapReason.SEQUENCE,
        ts=_ts("2024-01-02 14:30:02"),
        last_event_ts=_ts("2024-01-02 14:30:01"),
        expected_seq=8,
        received_seq=11,
    )
    assert gap.reason is GapReason.SEQUENCE
    assert gap.missing_count == 3
    drop = DroppedEvent(
        symbol=AAPL,
        reason=DropReason.DUPLICATE,
        ts=_ts("2024-01-02 14:30:01"),
        last_ts=_ts("2024-01-02 14:30:01"),
    )
    assert drop.reason is DropReason.DUPLICATE


def test_side_must_be_a_known_aggressor_code() -> None:
    with pytest.raises(ValueError, match="side"):
        TradeTick(symbol=AAPL, ts=_ts("2024-01-02 14:30:00"), price=1.0, size=1.0, side="X")


def test_from_frame_rejects_wrong_schema() -> None:
    bad = pd.DataFrame({"ts": [_ts("2024-01-02")], "px": [1.0]})
    with pytest.raises(ValueError, match="columns"):
        trades_from_frame(AAPL, bad)
    with pytest.raises(ValueError, match="columns"):
        quotes_from_frame(AAPL, bad)
