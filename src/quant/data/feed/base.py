"""``LiveFeed`` — vendor-agnostic real-time L1 seam (qs-lve.10).

A **parallel typed family** to :class:`~quant.data.tick.base.TickLobSource`, which is the
historical/recorded reader. Live is deliberately *not* bolted onto that ABC: the two have
different failure modes (a recorded fetch either returns a window or raises; a live
subscription drops, skips sequence numbers and goes silent) and different time semantics
(one clock vs. two). Like ``TickLobSource``, a ``LiveFeed`` is never the bars SoT and is
never registered in :data:`quant.data.ingest._SOURCE_BUILDERS`.

Layering:

``FeedTransport`` (one venue session, raw normalized events)
  → :class:`ReconnectingFeed` (sequencer discipline + staleness + backoff/resubscribe)
  → :class:`LiveFeed` consumers (marks view; a Nautilus live ``DataClient`` in ``qs-lve.17``).

Splitting transport from discipline is what makes the whole thing hermetically testable:
:class:`~quant.data.feed.replay.ReplayTransport` and a real websocket client differ only
in how bytes arrive, and both inherit the exact same, tested gap/ordering policy.
"""

from __future__ import annotations

import asyncio
import random
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from typing import ClassVar

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.feed.events import FeedEvent, MarketEvent
from quant.data.feed.reconnect import BackoffPolicy, FeedDisconnectedError, FeedUnrecoverableError
from quant.data.feed.sequencer import FeedSequencer, FeedStats, SequencePolicy


def utc_now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


class LiveFeed(ABC):
    """Subscribe to a set of :class:`Symbol` and stream normalized events.

    ``is_sot`` is always ``False`` — a live feed is an execution-side input, never the
    research data source of truth."""

    name: str = "base"
    is_sot: ClassVar[bool] = False

    def __init__(self, symbols: Iterable[Symbol] | None = None) -> None:
        self._symbols: tuple[Symbol, ...] = ()
        if symbols is not None:
            self.subscribe(symbols)

    @property
    def symbols(self) -> tuple[Symbol, ...]:
        return self._symbols

    def subscribe(self, symbols: Iterable[Symbol]) -> tuple[Symbol, ...]:
        """Add ``symbols`` to the subscription set. Idempotent; insertion-ordered.

        Call before :meth:`stream`; changing the set mid-stream is not supported here
        (a venue resubscribe mid-session is venue-specific — ``qs-lve.17`` territory)."""
        self._symbols = tuple(dict.fromkeys([*self._symbols, *symbols]))
        return self._symbols

    @abstractmethod
    def stream(self) -> AsyncIterator[FeedEvent]:
        """Yield normalized market events interleaved with gap/drop records."""


class FeedTransport(ABC):
    """One venue session's worth of raw (already normalized) L1 events.

    Implementations raise :class:`~quant.data.feed.reconnect.FeedDisconnectedError` from
    :meth:`session` to signal a recoverable drop; returning normally ends the stream."""

    name: str = "base"

    @abstractmethod
    def session(self, symbols: tuple[Symbol, ...]) -> AsyncIterator[MarketEvent]:
        """One connection attempt. Called again (resubscribe) after every disconnect."""


class ReconnectingFeed(LiveFeed):
    """The reusable live-feed body: discipline + staleness + bounded reconnect.

    Everything time-related is injectable (``clock``/``sleep``/``rand``) so the whole
    reconnect ladder is exercised deterministically without sleeping or touching a socket.
    """

    name = "reconnecting"

    def __init__(
        self,
        transport: FeedTransport,
        *,
        symbols: Iterable[Symbol] | None = None,
        policy: SequencePolicy | None = None,
        backoff: BackoffPolicy | None = None,
        clock: Callable[[], pd.Timestamp] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rand: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(symbols)
        self._transport = transport
        self._sequencer = FeedSequencer(policy)
        self._backoff = backoff or BackoffPolicy()
        self._now = clock or utc_now
        self._sleep = sleep or asyncio.sleep
        self._rand = rand or random.random
        #: Backoff waits actually incurred, in order — observable, not buried in a log.
        self.backoff_delays: list[float] = []

    @property
    def transport(self) -> FeedTransport:
        return self._transport

    @property
    def sequencer(self) -> FeedSequencer:
        return self._sequencer

    @property
    def stats(self) -> FeedStats:
        return self._sequencer.stats

    async def stream(self) -> AsyncIterator[FeedEvent]:
        attempt = 0
        resumed = False
        while True:
            started_at = self._now()
            self._sequencer.arm(self._symbols, started_at)
            if resumed:
                yield self._sequencer.on_reconnect(started_at, attempts=attempt)
            delivered = False
            try:
                async for raw in self._transport.session(self._symbols):
                    delivered = True
                    for out in self._sequencer.accept(raw):
                        yield out
                    for gap in self._sequencer.check_stale(self._now()):
                        yield gap
            except FeedDisconnectedError as exc:
                yield self._sequencer.on_disconnect(self._now(), detail=str(exc))
                if delivered:
                    attempt = 0  # a session that actually delivered resets the ladder
                attempt += 1
                if self._backoff.exhausted(attempt):
                    raise FeedUnrecoverableError(
                        f"{self.name}: giving up after {attempt} reconnect attempt(s) "
                        f"(max_attempts={self._backoff.max_attempts}); the feed is DOWN — "
                        "downstream marks are stale, not merely unchanged"
                    ) from exc
                delay = self._backoff.delay(attempt, rand=self._rand)
                self.backoff_delays.append(delay)
                await self._sleep(delay)
                resumed = True
                continue
            return


__all__ = ["FeedTransport", "LiveFeed", "ReconnectingFeed", "utc_now"]
