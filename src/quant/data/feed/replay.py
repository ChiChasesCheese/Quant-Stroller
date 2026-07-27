"""``ReplayFeed`` — the deterministic :class:`LiveFeed` (qs-lve.10).

A **first-class deliverable, not a test fixture**: every downstream live ticket
(``qs-lve.13`` intraday-to-paper, ``qs-lve.17`` the Nautilus ``TradingNode``) needs a
feed it can drive end-to-end with no credentials, no socket and no wall clock. Same
sequencer, same gap records, same reconnect ladder as a real venue transport — only the
byte source differs.

Scripted disconnects (``disconnect_after=``) exist so the reconnect path is exercised by
the same object downstream code uses, rather than by a bespoke mock that drifts from it.

What this **cannot** prove: anything about a specific venue's wire format, its sequence
number semantics, its heartbeat/ping frames, or its behaviour under a real network
partition. Those need creds and a socket (``qs-lve.17``).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.feed.base import FeedTransport, LiveFeed, ReconnectingFeed
from quant.data.feed.events import (
    FeedEvent,
    MarketEvent,
    quotes_from_frame,
    trades_from_frame,
)
from quant.data.feed.reconnect import BackoffPolicy, FeedDisconnectedError
from quant.data.feed.sequencer import SequencePolicy

_EPOCH = pd.Timestamp("1970-01-01", tz="UTC")


async def _no_sleep(_seconds: float) -> None:
    """Replay does not wall-clock-wait; the delay it *would* have waited is recorded
    in :attr:`ReconnectingFeed.backoff_delays` instead."""
    return None


class ReplayTransport(FeedTransport):
    """Deterministic transport over an injected event list.

    ``disconnect_after`` lists cursor positions (count of events already emitted across
    all sessions) at which the session raises
    :class:`~quant.data.feed.reconnect.FeedDisconnectedError`. Each position fires once, and
    the next session resumes at the same cursor — modelling a venue that drops mid-stream
    and keeps publishing while we are away only insofar as the injected list says so.
    """

    name = "replay"

    def __init__(
        self,
        events: Sequence[MarketEvent],
        *,
        disconnect_after: Sequence[int] | int | None = None,
    ) -> None:
        self._events = list(events)
        if disconnect_after is None:
            breaks: list[int] = []
        elif isinstance(disconnect_after, int):
            breaks = [disconnect_after]
        else:
            breaks = list(disconnect_after)
        self._breaks = breaks
        self._cursor = 0
        #: Symbol tuple passed to each session — proof that a reconnect resubscribes.
        self.sessions: list[tuple[Symbol, ...]] = []

    @property
    def events(self) -> list[MarketEvent]:
        return list(self._events)

    @property
    def clock_now(self) -> pd.Timestamp:
        """Replay's notion of "now": the clock of the last event handed out.

        Before anything is emitted it is the first event's clock, so a replayed stream is
        not spuriously "stale" the instant it starts."""
        if self._cursor == 0:
            return self._events[0].clock_ts if self._events else _EPOCH
        return self._events[self._cursor - 1].clock_ts

    async def session(self, symbols: tuple[Symbol, ...]) -> AsyncIterator[MarketEvent]:
        self.sessions.append(tuple(symbols))
        wanted = set(symbols)
        while self._cursor < len(self._events):
            if self._cursor in self._breaks:
                self._breaks.remove(self._cursor)
                raise FeedDisconnectedError(f"scripted disconnect at event {self._cursor}")
            event = self._events[self._cursor]
            self._cursor += 1
            if not wanted or event.symbol in wanted:
                yield event


def _merge(
    events: Sequence[MarketEvent] | None,
    ticks: Mapping[Symbol, pd.DataFrame] | None,
    quotes: Mapping[Symbol, pd.DataFrame] | None,
) -> list[MarketEvent]:
    """Build the replay tape.

    An injected ``events`` list is replayed **verbatim** — deliberately, so a caller can
    script out-of-order or duplicate delivery and see the sequencer react. Recorded
    frames are separate per-symbol series with no meaningful relative order of their own,
    so those are interleaved by venue timestamp (stable at ties). Mixing the two modes is
    rejected rather than resolved by a guess."""
    frames = bool(ticks) or bool(quotes)
    if events and frames:
        raise ValueError(
            "pass either an explicit `events` tape (replayed verbatim) or `ticks`/`quotes` "
            "frames (interleaved by venue ts) — not both; the merge order would be a guess"
        )
    if events:
        return list(events)
    out: list[MarketEvent] = []
    for symbol, frame in (ticks or {}).items():
        out.extend(trades_from_frame(symbol, frame))
    for symbol, frame in (quotes or {}).items():
        out.extend(quotes_from_frame(symbol, frame))
    out.sort(key=lambda e: e.ts)  # stable: equal timestamps keep declaration order
    return out


class ReplayFeed(ReconnectingFeed):
    """Deterministic ``LiveFeed`` driven by events and/or recorded tick/LOB frames.

    ``ticks`` / ``quotes`` take the canonical ``TICK_COLS`` / ``LOB_COLS`` frames — the
    same ones :class:`~quant.data.tick.recorded.RecordedTickLobSource` returns, so a
    recording replays as a live stream with no re-shaping."""

    name = "replay"

    def __init__(
        self,
        events: Sequence[MarketEvent] | None = None,
        *,
        ticks: Mapping[Symbol, pd.DataFrame] | None = None,
        quotes: Mapping[Symbol, pd.DataFrame] | None = None,
        symbols: Iterable[Symbol] | None = None,
        disconnect_after: Sequence[int] | int | None = None,
        policy: SequencePolicy | None = None,
        backoff: BackoffPolicy | None = None,
        clock: Callable[[], pd.Timestamp] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rand: Callable[[], float] | None = None,
    ) -> None:
        merged = _merge(events, ticks, quotes)
        transport = ReplayTransport(merged, disconnect_after=disconnect_after)
        super().__init__(
            transport,
            symbols=symbols if symbols is not None else dict.fromkeys(e.symbol for e in merged),
            policy=policy,
            backoff=backoff,
            clock=clock or (lambda: transport.clock_now),
            sleep=sleep or _no_sleep,
            rand=rand if rand is not None else (lambda: 0.5),
        )
        self._replay_transport = transport

    @property
    def events(self) -> list[MarketEvent]:
        return self._replay_transport.events


async def collect(feed: LiveFeed, *, limit: int | None = None) -> list[FeedEvent]:
    """Drain ``feed.stream()`` into a list — the hermetic driver's ``run to completion``."""
    out: list[FeedEvent] = []
    async for event in feed.stream():
        out.append(event)
        if limit is not None and len(out) >= limit:
            break
    return out


__all__ = ["ReplayFeed", "ReplayTransport", "collect"]
