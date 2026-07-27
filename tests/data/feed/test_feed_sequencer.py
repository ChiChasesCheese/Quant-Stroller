"""Timestamp discipline + gap detection (qs-lve.10) — the documented, tested policy.

Policy under test (deliberate choices, not accidents):

* **monotonic non-decreasing venue time** is enforced per symbol; equal timestamps are
  legal (two prints in the same nanosecond bucket).
* **out-of-order → DROP, never reorder.** A live feed has no future buffer; holding
  events back to sort them would trade a correctness illusion for real latency. Every
  drop is emitted as a :class:`DroppedEvent` record, so the count is *visible*.
* **duplicate → DROP**, distinguished from out-of-order so reconnect de-dup is countable.
* gaps (sequence / staleness / disconnect / reconnect) are **first-class records**.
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
)
from quant.data.feed.sequencer import FeedSequencer, SequencePolicy

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _trade(
    sec: int, *, price: float = 100.0, seq: int | None = None, size: float = 1.0
) -> TradeTick:
    return TradeTick(
        symbol=AAPL,
        ts=_ts(f"2024-01-02 14:30:{sec:02d}"),
        price=price,
        size=size,
        side="B",
        recv_ts=_ts(f"2024-01-02 14:30:{sec:02d}"),
        seq=seq,
    )


def test_in_order_events_pass_through_untouched() -> None:
    seq = FeedSequencer()
    out = [e for i in (0, 1, 2) for e in seq.accept(_trade(i))]
    assert out == [_trade(0), _trade(1), _trade(2)]
    assert seq.stats.accepted == 3
    assert seq.stats.dropped_out_of_order == 0


def test_equal_timestamps_are_legal_when_payload_differs() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(1, price=100.0))
    out = seq.accept(_trade(1, price=100.5))
    assert len(out) == 1 and isinstance(out[0], TradeTick)
    assert seq.stats.accepted == 2


def test_out_of_order_event_is_dropped_and_recorded() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(5))
    out = seq.accept(_trade(3))
    assert len(out) == 1
    drop = out[0]
    assert isinstance(drop, DroppedEvent)
    assert drop.reason is DropReason.OUT_OF_ORDER
    assert drop.ts == _ts("2024-01-02 14:30:03")
    assert drop.last_ts == _ts("2024-01-02 14:30:05")
    assert seq.stats.dropped_out_of_order == 1
    # the stream is NOT reordered: last accepted timestamp is unchanged
    assert seq.last_event_ts(AAPL) == _ts("2024-01-02 14:30:05")


def test_duplicate_event_is_dropped_and_labelled_duplicate() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(5))
    out = seq.accept(_trade(5))
    assert isinstance(out[0], DroppedEvent)
    assert out[0].reason is DropReason.DUPLICATE
    assert seq.stats.dropped_duplicate == 1
    assert seq.stats.dropped_out_of_order == 0


def test_sequence_number_gap_emits_gap_record_before_the_event() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(1, seq=7))
    out = seq.accept(_trade(2, seq=11))
    assert len(out) == 2
    gap, event = out
    assert isinstance(gap, FeedGap)
    assert gap.reason is GapReason.SEQUENCE
    assert gap.symbol == AAPL
    assert (gap.expected_seq, gap.received_seq) == (8, 11)
    assert gap.missing_count == 3
    assert isinstance(event, TradeTick)
    assert seq.stats.gaps_sequence == 1


def test_replayed_sequence_number_is_a_duplicate_not_a_gap() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(1, seq=7))
    out = seq.accept(_trade(2, seq=7))
    assert isinstance(out[0], DroppedEvent)
    assert out[0].reason is DropReason.DUPLICATE
    assert seq.stats.gaps_sequence == 0


def test_lower_sequence_number_is_out_of_order() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(1, seq=7))
    out = seq.accept(_trade(2, seq=5))
    assert isinstance(out[0], DroppedEvent)
    assert out[0].reason is DropReason.OUT_OF_ORDER
    assert out[0].seq == 5


def test_staleness_gap_fires_once_per_stale_period() -> None:
    seq = FeedSequencer(SequencePolicy(stale_after_sec=2.0))
    seq.accept(_trade(0))
    assert seq.check_stale(_ts("2024-01-02 14:30:01")) == []
    gaps = seq.check_stale(_ts("2024-01-02 14:30:05"))
    assert len(gaps) == 1
    assert gaps[0].reason is GapReason.STALE
    assert gaps[0].symbol == AAPL
    assert gaps[0].last_event_ts == _ts("2024-01-02 14:30:00")
    assert gaps[0].stale_sec == pytest.approx(5.0)
    # not re-raised every poll while still stale
    assert seq.check_stale(_ts("2024-01-02 14:30:06")) == []
    # a fresh event re-arms the detector
    seq.accept(_trade(7))
    assert seq.check_stale(_ts("2024-01-02 14:30:20")) != []
    assert seq.stats.gaps_stale == 2


def test_subscribed_but_silent_symbol_is_still_detected_as_stale() -> None:
    """A symbol that never printed is exactly the case a naive detector misses."""
    seq = FeedSequencer(SequencePolicy(stale_after_sec=2.0))
    seq.arm([AAPL, MSFT], _ts("2024-01-02 14:30:00"))
    gaps = seq.check_stale(_ts("2024-01-02 14:30:10"))
    assert {g.symbol for g in gaps} == {AAPL, MSFT}
    assert all(g.last_event_ts is None for g in gaps)


def test_staleness_can_be_disabled() -> None:
    seq = FeedSequencer(SequencePolicy(stale_after_sec=None))
    seq.accept(_trade(0))
    assert seq.check_stale(_ts("2030-01-01")) == []


def test_disconnect_is_a_feed_wide_gap_record() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(0))
    gap = seq.on_disconnect(_ts("2024-01-02 14:30:09"), detail="socket closed")
    assert gap.symbol is None  # feed-wide, not per-symbol
    assert gap.reason is GapReason.DISCONNECT
    assert "socket closed" in gap.detail
    assert seq.stats.disconnects == 1


def test_reconnect_marker_refuses_to_claim_continuity_and_resets_sequence_state() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(1, seq=7))
    seq.on_disconnect(_ts("2024-01-02 14:30:05"))
    gap = seq.on_reconnect(_ts("2024-01-02 14:30:06"), attempts=2)
    assert gap.reason is GapReason.RECONNECT
    assert gap.symbol is None
    assert "continuity" in gap.detail.lower()
    assert seq.stats.reconnects == 1
    # venue sequence numbers restart per session -> no phantom "gap of 1000"
    out = seq.accept(_trade(7, seq=1))
    assert len(out) == 1 and isinstance(out[0], TradeTick)
    # ...but venue *time* monotonicity is still enforced across the reconnect
    stale_after_reconnect = seq.accept(_trade(2, seq=2))
    assert isinstance(stale_after_reconnect[0], DroppedEvent)


def test_per_symbol_state_is_independent() -> None:
    seq = FeedSequencer()
    seq.accept(_trade(9))
    msft = TradeTick(symbol=MSFT, ts=_ts("2024-01-02 14:30:01"), price=1.0, size=1.0, side="B")
    out = seq.accept(msft)
    assert isinstance(out[0], TradeTick)  # MSFT is not judged against AAPL's clock


def test_clock_skew_is_observable_not_swallowed() -> None:
    seq = FeedSequencer()
    ev = TradeTick(
        symbol=AAPL,
        ts=_ts("2024-01-02 14:30:00"),
        price=1.0,
        size=1.0,
        side="B",
        recv_ts=_ts("2024-01-02 14:30:00.400"),
    )
    seq.accept(ev)
    assert seq.skew_sec(AAPL) == pytest.approx(0.4)
    assert seq.stats.max_skew_sec == pytest.approx(0.4)


def test_quotes_go_through_the_same_discipline() -> None:
    seq = FeedSequencer()
    first = QuoteTick(
        symbol=AAPL, ts=_ts("2024-01-02 14:30:05"), bid_px=1.0, bid_sz=1.0, ask_px=2.0, ask_sz=1.0
    )
    late = QuoteTick(
        symbol=AAPL, ts=_ts("2024-01-02 14:30:04"), bid_px=1.0, bid_sz=1.0, ask_px=2.0, ask_sz=1.0
    )
    seq.accept(first)
    out = seq.accept(late)
    assert isinstance(out[0], DroppedEvent)
    assert out[0].reason is DropReason.OUT_OF_ORDER
