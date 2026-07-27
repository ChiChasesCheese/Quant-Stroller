"""Real-time L1 market-data feed handler (qs-lve.10) — **non-SoT**, never default ingest.

Subscribe to a venue's trade/quote stream, normalize into the *existing*
``TICK_COLS`` / ``LOB_COLS`` contract, enforce timestamp discipline, detect gaps and
reconnect — and hand the live marks to the execution side.

Seam map:

============================  =========================================================
:class:`LiveFeed`             vendor-agnostic ABC; parallel family to ``TickLobSource``
:class:`FeedTransport`        one venue session (the only vendor-specific part)
:class:`ReconnectingFeed`     discipline + staleness + bounded backoff/resubscribe
:class:`ReplayFeed`           deterministic driver for hermetic downstream tests
:class:`FeedSequencer`        ordering/duplicate policy + gap records
:class:`FeedMarks`            latest marks for ``LiveHeartbeat.run(marks_fn=...)``
============================  =========================================================

Honesty invariants enforced by the tests in ``tests/data/feed/``:

* a gap is a record in the stream, never a swallowed warning, and nothing is ever
  interpolated across one;
* a stale or gapped mark is refused, never served as fresh;
* continuity across a reconnect is explicitly **not** claimed.

This package is never registered in :data:`quant.data.ingest._SOURCE_BUILDERS`; the bars
source of truth remains ``raw → bars → panel``.
"""

from __future__ import annotations

from quant.data.feed.base import FeedTransport, LiveFeed, ReconnectingFeed, utc_now
from quant.data.feed.events import (
    DroppedEvent,
    DropReason,
    FeedEvent,
    FeedGap,
    GapReason,
    MarketEvent,
    QuoteTick,
    TradeTick,
    quotes_from_frame,
    quotes_to_frame,
    trades_from_frame,
    trades_to_frame,
)
from quant.data.feed.marks import FeedMarks, Mark, MarkStatus, StaleMarkError, pump_marks
from quant.data.feed.reconnect import BackoffPolicy, FeedDisconnectedError, FeedUnrecoverableError
from quant.data.feed.replay import ReplayFeed, ReplayTransport, collect
from quant.data.feed.sequencer import FeedSequencer, FeedStats, SequencePolicy

__all__ = [
    "BackoffPolicy",
    "DropReason",
    "DroppedEvent",
    "FeedDisconnectedError",
    "FeedEvent",
    "FeedGap",
    "FeedMarks",
    "FeedSequencer",
    "FeedStats",
    "FeedTransport",
    "FeedUnrecoverableError",
    "GapReason",
    "LiveFeed",
    "Mark",
    "MarkStatus",
    "MarketEvent",
    "QuoteTick",
    "ReconnectingFeed",
    "ReplayFeed",
    "ReplayTransport",
    "SequencePolicy",
    "StaleMarkError",
    "TradeTick",
    "collect",
    "pump_marks",
    "quotes_from_frame",
    "quotes_to_frame",
    "trades_from_frame",
    "trades_to_frame",
    "utc_now",
]
