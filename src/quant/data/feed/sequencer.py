"""Timestamp discipline + gap detection for a live L1 feed (qs-lve.10).

This module is the honest core of the feed handler, and every choice in it is a
**policy we picked and test**, not an accident:

1. **Monotonic non-decreasing venue time, per symbol.** Equal timestamps are legal
   (two prints inside the same nanosecond bucket); strictly earlier ones are not.
2. **Out-of-order → drop, never reorder.** Reordering a live stream means buffering
   events for a window you cannot size correctly, paying that latency on every message,
   and *still* being wrong when the straggler exceeds the window. We drop, and emit a
   :class:`~quant.data.feed.events.DroppedEvent` so the loss is counted and visible.
   (Historical/recorded research paths sort — that is `TickLobSource`, a different ABC.)
3. **Duplicate → drop**, labelled separately from out-of-order so reconnect de-dup is
   measurable. With venue sequence numbers a duplicate is exact (``seq == last_seq``).
   Without them, an identical payload at an identical timestamp is *indistinguishable*
   from a re-delivery, so we drop it — a feed that can tell the difference must supply
   ``seq``. This is a known, documented false-positive risk, not a claim of perfection.
4. **Gaps are data.** Sequence skips, staleness, disconnects and reconnects are emitted
   as :class:`~quant.data.feed.events.FeedGap` records. Nothing is ever interpolated
   across one.
5. **Reconnect resets sequence state, not time state.** Venues restart sequence numbers
   per session, so carrying ``last_seq`` across a reconnect would invent a phantom gap;
   venue *time* must still march forward, so ``last_ts`` is kept.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.feed.events import (
    DroppedEvent,
    DropReason,
    FeedEvent,
    FeedGap,
    GapReason,
    MarketEvent,
    TradeTick,
)


@dataclass(frozen=True, slots=True)
class SequencePolicy:
    """Tunables for the discipline above. ``stale_after_sec=None`` disables staleness."""

    stale_after_sec: float | None = 5.0

    def __post_init__(self) -> None:
        if self.stale_after_sec is not None and self.stale_after_sec <= 0:
            raise ValueError("stale_after_sec must be > 0 or None")


@dataclass
class FeedStats:
    """Counters a monitor (``qs-lve.15``) can read without re-parsing the stream."""

    accepted: int = 0
    dropped_out_of_order: int = 0
    dropped_duplicate: int = 0
    gaps_sequence: int = 0
    gaps_stale: int = 0
    disconnects: int = 0
    reconnects: int = 0
    max_skew_sec: float | None = None

    @property
    def dropped(self) -> int:
        return self.dropped_out_of_order + self.dropped_duplicate


@dataclass
class _SymbolState:
    last_ts: pd.Timestamp | None = None
    last_clock_ts: pd.Timestamp | None = None
    last_seq: int | None = None
    last_payload: tuple[object, ...] | None = None
    skew_sec: float | None = None
    stale_flagged: bool = False
    seen: bool = False


def _payload(event: MarketEvent) -> tuple[object, ...]:
    """Value identity of an event, used only for duplicate detection."""
    if isinstance(event, TradeTick):
        return (float(event.price), float(event.size), str(event.side))
    return (
        float(event.bid_px),
        float(event.bid_sz),
        float(event.ask_px),
        float(event.ask_sz),
    )


class FeedSequencer:
    """Per-symbol timestamp/sequence discipline + gap detection. Pure and synchronous.

    Deliberately transport-free: every :class:`~quant.data.feed.base.LiveFeed`
    implementation pipes its raw normalized events through one of these, so replay and a
    real venue socket get **the same** discipline (and the same tests)."""

    def __init__(self, policy: SequencePolicy | None = None) -> None:
        self._policy = policy or SequencePolicy()
        self._state: dict[Symbol, _SymbolState] = {}
        self._stats = FeedStats()

    @property
    def policy(self) -> SequencePolicy:
        return self._policy

    @property
    def stats(self) -> FeedStats:
        return self._stats

    def last_event_ts(self, symbol: Symbol) -> pd.Timestamp | None:
        state = self._state.get(symbol)
        return None if state is None else state.last_ts

    def skew_sec(self, symbol: Symbol) -> float | None:
        """Last observed ``recv_ts - ts`` for ``symbol`` — clock skew stays visible."""
        state = self._state.get(symbol)
        return None if state is None else state.skew_sec

    def arm(self, symbols: Iterable[Symbol], now: pd.Timestamp) -> None:
        """Start the staleness clock for ``symbols`` at ``now``.

        Called on (re)subscribe so a symbol that never prints at all is still detected —
        that is precisely the case a "time since last event" detector misses."""
        for symbol in symbols:
            state = self._state.setdefault(symbol, _SymbolState())
            if state.last_clock_ts is None:
                state.last_clock_ts = now
                state.stale_flagged = False

    def accept(self, event: MarketEvent) -> list[FeedEvent]:
        """Run one raw event through the discipline.

        Returns what should go downstream: either ``[DroppedEvent]``, or any detected
        ``FeedGap`` records **followed by** the accepted event (gap first, so a consumer
        that invalidates state on a gap does so before seeing the post-gap price)."""
        state = self._state.setdefault(event.symbol, _SymbolState())
        drop = self._classify_drop(event, state)
        if drop is not None:
            if drop.reason is DropReason.DUPLICATE:
                self._stats.dropped_duplicate += 1
            else:
                self._stats.dropped_out_of_order += 1
            return [drop]

        out: list[FeedEvent] = []
        if event.seq is not None and state.last_seq is not None and event.seq > state.last_seq + 1:
            self._stats.gaps_sequence += 1
            out.append(
                FeedGap(
                    symbol=event.symbol,
                    reason=GapReason.SEQUENCE,
                    ts=event.ts,
                    last_event_ts=state.last_ts,
                    expected_seq=state.last_seq + 1,
                    received_seq=event.seq,
                    detail="venue sequence skipped; the missing messages are gone, not interpolated",
                )
            )

        state.last_ts = event.ts
        state.last_clock_ts = event.clock_ts
        state.last_payload = _payload(event)
        state.stale_flagged = False
        state.seen = True
        if event.seq is not None:
            state.last_seq = event.seq
        skew = event.skew_sec
        if skew is not None:
            state.skew_sec = skew
            current = self._stats.max_skew_sec
            self._stats.max_skew_sec = skew if current is None else max(current, skew)
        self._stats.accepted += 1
        out.append(event)
        return out

    def check_stale(self, now: pd.Timestamp) -> list[FeedGap]:
        """Staleness sweep. Fires **once** per stale period; a fresh event re-arms it."""
        budget = self._policy.stale_after_sec
        if budget is None:
            return []
        gaps: list[FeedGap] = []
        for symbol, state in self._state.items():
            if state.last_clock_ts is None or state.stale_flagged:
                continue
            silence = float((now - state.last_clock_ts).total_seconds())
            if silence <= budget:
                continue
            state.stale_flagged = True
            self._stats.gaps_stale += 1
            gaps.append(
                FeedGap(
                    symbol=symbol,
                    reason=GapReason.STALE,
                    ts=now,
                    last_event_ts=state.last_ts if state.seen else None,
                    detail=(
                        f"no event for {silence:.3f}s (budget {budget}s); "
                        "the mark is unknown, not unchanged"
                    ),
                )
            )
        return gaps

    def on_disconnect(self, now: pd.Timestamp, *, detail: str = "") -> FeedGap:
        """Feed-wide disconnect marker."""
        self._stats.disconnects += 1
        return FeedGap(
            symbol=None,
            reason=GapReason.DISCONNECT,
            ts=now,
            detail=detail or "transport dropped",
        )

    def on_reconnect(self, now: pd.Timestamp, *, attempts: int, detail: str = "") -> FeedGap:
        """Post-reconnect marker. Resets per-session sequence state; keeps time state.

        We cannot claim continuity across a reconnect — whatever the venue published
        while we were away is simply gone. That statement lives in the data."""
        self._stats.reconnects += 1
        for state in self._state.values():
            state.last_seq = None
            state.stale_flagged = False
        suffix = f" ({detail})" if detail else ""
        return FeedGap(
            symbol=None,
            reason=GapReason.RECONNECT,
            ts=now,
            detail=(
                f"resubscribed after {attempts} attempt(s){suffix}; "
                "continuity across the break is NOT claimed — messages published while "
                "disconnected are lost and are never interpolated"
            ),
        )

    # ------------------------------------------------------------------ internals

    def _classify_drop(self, event: MarketEvent, state: _SymbolState) -> DroppedEvent | None:
        if event.seq is not None and state.last_seq is not None:
            if event.seq == state.last_seq:
                return self._drop(event, state, DropReason.DUPLICATE)
            if event.seq < state.last_seq:
                return self._drop(event, state, DropReason.OUT_OF_ORDER)
        if state.last_ts is not None:
            if event.ts < state.last_ts:
                return self._drop(event, state, DropReason.OUT_OF_ORDER)
            if (
                event.ts == state.last_ts
                and (event.seq is None or state.last_seq is None)
                and state.last_payload == _payload(event)
            ):
                return self._drop(event, state, DropReason.DUPLICATE)
        return None

    @staticmethod
    def _drop(event: MarketEvent, state: _SymbolState, reason: DropReason) -> DroppedEvent:
        return DroppedEvent(
            symbol=event.symbol,
            reason=reason,
            ts=event.ts,
            last_ts=state.last_ts,
            seq=event.seq,
        )


__all__ = ["FeedSequencer", "FeedStats", "SequencePolicy"]
