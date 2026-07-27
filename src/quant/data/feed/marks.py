"""``FeedMarks`` — latest live marks, shaped for ``LiveHeartbeat.run(marks_fn=...)``.

``LiveEngine`` currently receives its marks from whoever calls it. This is the piece that
lets the *feed* supply them (qs-lve.10) without inventing a second mark source or a
second OMS.

The one rule that matters: **a stale or gapped mark is never served as fresh.**

* :meth:`FeedMarks.marks` omits it. ``LiveEngine.tick`` then records the symbol under
  ``TickResult.skipped`` and does nothing for it — a dead feed degrades to inaction,
  which is the correct failure mode.
* :meth:`FeedMarks.marks_strict` raises :class:`StaleMarkError` instead, naming the
  offenders, for callers that must not trade a silently-truncated subset of a book.

A :class:`~quant.data.feed.events.FeedGap` invalidates the affected mark (feed-wide gaps
invalidate all of them) until a fresh print arrives. Nothing is interpolated across a
gap and the last-known price is never carried over it — "we don't know" is a state we are
willing to be in.

Freshness is measured against ``clock_ts`` (local receive time when the transport
recorded one, else venue time), because the local clock is the only one we control.
Venue-vs-local drift is reported separately as skew, and ``max_skew_sec`` can refuse a
mark whose venue clock has wandered too far.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.feed.base import LiveFeed, utc_now
from quant.data.feed.events import FeedEvent, FeedGap, QuoteTick, TradeTick


class StaleMarkError(RuntimeError):
    """A caller demanded marks that the feed cannot honestly provide."""


class MarkStatus(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    GAPPED = "gapped"
    SKEWED = "skewed"


@dataclass(frozen=True, slots=True)
class Mark:
    """One observed price, with the provenance needed to judge whether to trust it."""

    symbol: Symbol
    price: float
    ts: pd.Timestamp  # venue event time
    clock_ts: pd.Timestamp  # freshness clock (recv_ts when known, else ts)
    source: str  # "trade" | "quote_mid"
    skew_sec: float | None = None


class FeedMarks:
    """Latest-mark view fed by a :class:`LiveFeed` stream.

    ``quote_price`` selects how a :class:`QuoteTick` becomes a mark: ``"mid"`` (default),
    ``"bid"`` or ``"ask"``. A one-sided book produces **no** mark under ``"mid"`` — half
    a book is not a price."""

    def __init__(
        self,
        *,
        max_age_sec: float = 5.0,
        max_skew_sec: float | None = None,
        quote_price: str = "mid",
        clock: Callable[[], pd.Timestamp] | None = None,
    ) -> None:
        if max_age_sec <= 0:
            raise ValueError("max_age_sec must be > 0")
        if quote_price not in {"mid", "bid", "ask"}:
            raise ValueError(f"quote_price must be mid/bid/ask, got {quote_price!r}")
        self.max_age_sec = float(max_age_sec)
        self.max_skew_sec = None if max_skew_sec is None else float(max_skew_sec)
        self.quote_price = quote_price
        self._clock = clock or utc_now
        self._marks: dict[Symbol, Mark] = {}
        self._gapped: set[Symbol] = set()

    # ---------------------------------------------------------------- ingestion

    def apply(self, event: FeedEvent) -> None:
        """Fold one feed event into the view. Gaps invalidate; drops change nothing."""
        if isinstance(event, TradeTick):
            self._set(
                Mark(
                    symbol=event.symbol,
                    price=float(event.price),
                    ts=event.ts,
                    clock_ts=event.clock_ts,
                    source="trade",
                    skew_sec=event.skew_sec,
                )
            )
            return
        if isinstance(event, QuoteTick):
            price = self._quote_price(event)
            if price is None:
                return
            self._set(
                Mark(
                    symbol=event.symbol,
                    price=price,
                    ts=event.ts,
                    clock_ts=event.clock_ts,
                    source=f"quote_{self.quote_price}",
                    skew_sec=event.skew_sec,
                )
            )
            return
        if isinstance(event, FeedGap):
            if event.symbol is None:
                self._gapped.update(self._marks)
            else:
                self._gapped.add(event.symbol)

    def apply_all(self, events: Iterable[FeedEvent]) -> None:
        for event in events:
            self.apply(event)

    # -------------------------------------------------------------------- reads

    def latest(self, symbol: Symbol) -> Mark | None:
        """The last observation, regardless of freshness — refused is not erased."""
        return self._marks.get(symbol)

    def age_sec(self, symbol: Symbol, *, now: pd.Timestamp | None = None) -> float | None:
        mark = self._marks.get(symbol)
        if mark is None:
            return None
        return float(((now or self._clock()) - mark.clock_ts).total_seconds())

    def gapped(self) -> set[Symbol]:
        """Symbols whose mark is invalidated by a gap until the next fresh print."""
        return set(self._gapped)

    def status(self, *, now: pd.Timestamp | None = None) -> dict[Symbol, MarkStatus]:
        at = now or self._clock()
        return {symbol: self._status(symbol, at) for symbol in self._marks}

    def marks(self, *, now: pd.Timestamp | None = None) -> dict[Symbol, float]:
        """Fresh marks only. Stale / gapped / skewed symbols are **omitted**."""
        at = now or self._clock()
        return {
            symbol: mark.price
            for symbol, mark in self._marks.items()
            if self._status(symbol, at) is MarkStatus.FRESH
        }

    def marks_strict(
        self,
        symbols: Iterable[Symbol] | None = None,
        *,
        now: pd.Timestamp | None = None,
    ) -> dict[Symbol, float]:
        """Like :meth:`marks`, but raise :class:`StaleMarkError` instead of omitting.

        A symbol that never printed at all is an offender too — "no data" must not read
        as "nothing to do" for a caller that asked for it by name."""
        at = now or self._clock()
        wanted = list(symbols) if symbols is not None else list(self._marks)
        out: dict[Symbol, float] = {}
        bad: list[str] = []
        for symbol in wanted:
            mark = self._marks.get(symbol)
            if mark is None:
                bad.append(f"{symbol}=never-printed")
                continue
            state = self._status(symbol, at)
            if state is MarkStatus.FRESH:
                out[symbol] = mark.price
            else:
                bad.append(f"{symbol}={state.value}")
        if bad:
            raise StaleMarkError(
                "refusing to serve marks the feed cannot vouch for: " + ", ".join(sorted(bad))
            )
        return out

    def marks_fn(self) -> Callable[[], dict[Symbol, float]]:
        """A zero-arg callable shaped for ``LiveHeartbeat.run(marks_fn=...)``."""
        return lambda: self.marks()

    # ---------------------------------------------------------------- internals

    def _set(self, mark: Mark) -> None:
        self._marks[mark.symbol] = mark
        self._gapped.discard(mark.symbol)

    def _quote_price(self, quote: QuoteTick) -> float | None:
        if self.quote_price == "mid":
            return quote.mid
        raw = quote.bid_px if self.quote_price == "bid" else quote.ask_px
        value = float(raw)
        return value if value == value and value not in (float("inf"), float("-inf")) else None

    def _status(self, symbol: Symbol, at: pd.Timestamp) -> MarkStatus:
        if symbol in self._gapped:
            return MarkStatus.GAPPED
        mark = self._marks[symbol]
        if (
            self.max_skew_sec is not None
            and mark.skew_sec is not None
            and abs(mark.skew_sec) > self.max_skew_sec
        ):
            return MarkStatus.SKEWED
        if float((at - mark.clock_ts).total_seconds()) > self.max_age_sec:
            return MarkStatus.STALE
        return MarkStatus.FRESH


async def pump_marks(
    feed: LiveFeed,
    marks: FeedMarks,
    *,
    max_events: int | None = None,
) -> list[FeedEvent]:
    """Drive ``feed`` into ``marks``, returning every event seen (gaps included).

    The event list is returned rather than swallowed so a caller can act on gaps —
    ``qs-lve.14``/``.15`` need them, and a mark view alone cannot express "we went dark"."""
    seen: list[FeedEvent] = []
    async for event in feed.stream():
        marks.apply(event)
        seen.append(event)
        if max_events is not None and len(seen) >= max_events:
            break
    return seen


__all__ = ["FeedMarks", "Mark", "MarkStatus", "StaleMarkError", "pump_marks"]
