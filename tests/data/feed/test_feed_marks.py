"""Latest-marks view fed by the live stream (qs-lve.10).

Policy under test: **a stale or gapped mark is never served as fresh.** ``marks()``
omits it (``LiveEngine`` then reports the symbol under ``skipped`` and does nothing —
the correct failure mode); ``marks_strict()`` raises instead, for callers that must
not silently trade a subset of the book.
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
from quant.data.feed.marks import FeedMarks, MarkStatus, StaleMarkError

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _trade(sec: int, *, symbol: Symbol = AAPL, price: float = 100.0) -> TradeTick:
    at = _ts(f"2024-01-02 14:30:{sec:02d}")
    return TradeTick(symbol=symbol, ts=at, price=price, size=1.0, side="B", recv_ts=at)


def test_trade_sets_the_latest_mark() -> None:
    marks = FeedMarks(max_age_sec=5.0)
    marks.apply(_trade(0, price=100.0))
    marks.apply(_trade(1, price=101.0))
    assert marks.marks(now=_ts("2024-01-02 14:30:02")) == {AAPL: 101.0}
    latest = marks.latest(AAPL)
    assert latest is not None
    assert latest.source == "trade"


def test_quote_mark_is_the_mid_of_a_two_sided_book() -> None:
    marks = FeedMarks(max_age_sec=5.0)
    at = _ts("2024-01-02 14:30:00")
    marks.apply(
        QuoteTick(symbol=AAPL, ts=at, bid_px=99.0, bid_sz=1.0, ask_px=101.0, ask_sz=1.0, recv_ts=at)
    )
    assert marks.marks(now=_ts("2024-01-02 14:30:01")) == {AAPL: 100.0}
    latest = marks.latest(AAPL)
    assert latest is not None and latest.source == "quote_mid"


def test_one_sided_quote_does_not_produce_a_mark() -> None:
    marks = FeedMarks(max_age_sec=5.0)
    at = _ts("2024-01-02 14:30:00")
    marks.apply(
        QuoteTick(
            symbol=AAPL,
            ts=at,
            bid_px=float("nan"),
            bid_sz=0.0,
            ask_px=101.0,
            ask_sz=1.0,
            recv_ts=at,
        )
    )
    assert marks.marks(now=_ts("2024-01-02 14:30:01")) == {}
    assert marks.latest(AAPL) is None


def test_stale_mark_is_refused_not_silently_served() -> None:
    marks = FeedMarks(max_age_sec=5.0)
    marks.apply(_trade(0, price=100.0))
    now = _ts("2024-01-02 14:30:30")
    assert marks.marks(now=now) == {}
    assert marks.status(now=now)[AAPL] is MarkStatus.STALE
    # the underlying observation is still inspectable — refused, not erased
    latest = marks.latest(AAPL)
    assert latest is not None and latest.price == 100.0
    assert marks.age_sec(AAPL, now=now) == pytest.approx(30.0)


def test_marks_strict_raises_and_names_the_offenders() -> None:
    marks = FeedMarks(max_age_sec=5.0)
    marks.apply(_trade(0))
    marks.apply(_trade(0, symbol=MSFT))
    marks.apply(_trade(29, symbol=MSFT))
    now = _ts("2024-01-02 14:30:30")
    with pytest.raises(StaleMarkError, match=r"us\.stock\.AAPL"):
        marks.marks_strict(now=now)
    # restricting the request to the fresh symbol is fine
    assert marks.marks_strict([MSFT], now=now) == {MSFT: 100.0}


def test_marks_strict_raises_on_a_symbol_that_never_printed() -> None:
    marks = FeedMarks(max_age_sec=5.0)
    with pytest.raises(StaleMarkError, match=r"us\.stock\.AAPL"):
        marks.marks_strict([AAPL], now=_ts("2024-01-02 14:30:00"))
    assert marks.status(now=_ts("2024-01-02 14:30:00")).get(AAPL) is None


def test_gap_invalidates_the_affected_mark_until_a_fresh_print() -> None:
    marks = FeedMarks(max_age_sec=60.0)
    marks.apply(_trade(0, price=100.0))
    marks.apply(
        FeedGap(
            symbol=AAPL,
            reason=GapReason.SEQUENCE,
            ts=_ts("2024-01-02 14:30:01"),
            last_event_ts=_ts("2024-01-02 14:30:00"),
            expected_seq=2,
            received_seq=5,
        )
    )
    now = _ts("2024-01-02 14:30:02")
    assert marks.marks(now=now) == {}  # never carry a price across a gap
    assert marks.status(now=now)[AAPL] is MarkStatus.GAPPED
    marks.apply(_trade(3, price=102.0))
    assert marks.marks(now=_ts("2024-01-02 14:30:04")) == {AAPL: 102.0}


def test_feed_wide_gap_invalidates_every_mark() -> None:
    marks = FeedMarks(max_age_sec=60.0)
    marks.apply(_trade(0))
    marks.apply(_trade(0, symbol=MSFT))
    marks.apply(FeedGap(symbol=None, reason=GapReason.DISCONNECT, ts=_ts("2024-01-02 14:30:01")))
    now = _ts("2024-01-02 14:30:02")
    assert marks.marks(now=now) == {}
    assert set(marks.gapped()) == {AAPL, MSFT}


def test_dropped_events_do_not_move_the_mark() -> None:
    marks = FeedMarks(max_age_sec=60.0)
    marks.apply(_trade(5, price=100.0))
    marks.apply(
        DroppedEvent(
            symbol=AAPL,
            reason=DropReason.OUT_OF_ORDER,
            ts=_ts("2024-01-02 14:30:03"),
            last_ts=_ts("2024-01-02 14:30:05"),
        )
    )
    assert marks.marks(now=_ts("2024-01-02 14:30:06")) == {AAPL: 100.0}


def test_excessive_clock_skew_refuses_the_mark() -> None:
    marks = FeedMarks(max_age_sec=60.0, max_skew_sec=1.0)
    marks.apply(
        TradeTick(
            symbol=AAPL,
            ts=_ts("2024-01-02 14:29:00"),  # venue clock 60s behind our receive clock
            price=100.0,
            size=1.0,
            side="B",
            recv_ts=_ts("2024-01-02 14:30:00"),
        )
    )
    now = _ts("2024-01-02 14:30:01")
    assert marks.marks(now=now) == {}
    assert marks.status(now=now)[AAPL] is MarkStatus.SKEWED


def test_marks_fn_is_shaped_for_live_heartbeat() -> None:
    marks = FeedMarks(max_age_sec=5.0, clock=lambda: _ts("2024-01-02 14:30:02"))
    marks.apply(_trade(0, price=100.0))
    fn = marks.marks_fn()
    assert callable(fn)
    assert fn() == {AAPL: 100.0}
