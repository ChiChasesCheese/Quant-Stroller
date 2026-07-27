"""Normalized live L1 event family (qs-lve.10).

One schema, not two: :class:`TradeTick` / :class:`QuoteTick` field names and dtypes line
up 1:1 with the recorded-side contract in :mod:`quant.data.tick.base`
(``TICK_COLS`` / ``LOB_COLS``), so a batch of live events becomes the canonical frames
with :func:`trades_to_frame` / :func:`quotes_to_frame` and nothing has to be re-declared.

Two clocks, kept apart on purpose:

* ``ts`` — **venue** event time (what the exchange stamped), UTC.
* ``recv_ts`` — **local** receive time (when our process saw it), UTC, or ``None`` when
  the transport did not record one (recorded replay has no local clock — we say
  ``None`` rather than fabricating ``recv_ts = ts``).

``skew_sec`` = ``recv_ts - ts`` is therefore observable rather than baked away; a venue
clock drifting against ours shows up as a number instead of as silently "fresh" data.

:class:`FeedGap` and :class:`DroppedEvent` are **records in the stream**, not log lines:
``qs-lve.14`` / ``.15`` must be able to act on a gap, and a swallowed warning is not
something you can act on.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.tick.base import LOB_COLS, TICK_COLS, empty_lob, empty_ticks

#: Aggressor codes shared with ``TICK_COLS['side']`` — B / S / U(nknown).
TRADE_SIDES = frozenset({"B", "S", "U"})


def _utc(ts: pd.Timestamp) -> pd.Timestamp:
    out = pd.Timestamp(ts)
    return out.tz_localize("UTC") if out.tzinfo is None else out.tz_convert("UTC")


def _finite(x: float) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(float(x))


class GapReason(StrEnum):
    """Why continuity in the stream is broken. All four are first-class data."""

    SEQUENCE = "sequence"  # venue sequence numbers skipped
    STALE = "stale"  # nothing arrived inside the staleness budget
    DISCONNECT = "disconnect"  # transport dropped
    RECONNECT = "reconnect"  # resubscribed — continuity across the break is NOT claimed


class DropReason(StrEnum):
    """Why a received event did not enter the accepted stream."""

    OUT_OF_ORDER = "out_of_order"
    DUPLICATE = "duplicate"


@dataclass(frozen=True, slots=True)
class TradeTick:
    """A normalized trade print. Maps to ``TICK_COLS`` (``ts/price/size/side``)."""

    symbol: Symbol
    ts: pd.Timestamp
    price: float
    size: float
    side: str = "U"
    recv_ts: pd.Timestamp | None = None
    seq: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ts", _utc(self.ts))
        if self.recv_ts is not None:
            object.__setattr__(self, "recv_ts", _utc(self.recv_ts))
        if self.side not in TRADE_SIDES:
            raise ValueError(
                f"unknown aggressor side {self.side!r}; expected one of {sorted(TRADE_SIDES)}"
            )

    @property
    def clock_ts(self) -> pd.Timestamp:
        """Freshness clock: local receive time when recorded, else venue time.

        The fallback is documented, not silent — ``skew_sec is None`` marks it."""
        return self.ts if self.recv_ts is None else self.recv_ts

    @property
    def skew_sec(self) -> float | None:
        """``recv_ts - ts`` in seconds, or ``None`` when no local clock was recorded."""
        if self.recv_ts is None:
            return None
        return float((self.recv_ts - self.ts).total_seconds())


@dataclass(frozen=True, slots=True)
class QuoteTick:
    """A normalized top-of-book (L1) snapshot. Maps to ``LOB_COLS``."""

    symbol: Symbol
    ts: pd.Timestamp
    bid_px: float
    bid_sz: float
    ask_px: float
    ask_sz: float
    recv_ts: pd.Timestamp | None = None
    seq: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ts", _utc(self.ts))
        if self.recv_ts is not None:
            object.__setattr__(self, "recv_ts", _utc(self.recv_ts))

    @property
    def two_sided(self) -> bool:
        return _finite(self.bid_px) and _finite(self.ask_px)

    @property
    def mid(self) -> float | None:
        """Mid price, or ``None`` for a one-sided book — half a book is not a price."""
        if not self.two_sided:
            return None
        return (float(self.bid_px) + float(self.ask_px)) / 2.0

    @property
    def spread(self) -> float | None:
        if not self.two_sided:
            return None
        return float(self.ask_px) - float(self.bid_px)

    @property
    def clock_ts(self) -> pd.Timestamp:
        return self.ts if self.recv_ts is None else self.recv_ts

    @property
    def skew_sec(self) -> float | None:
        if self.recv_ts is None:
            return None
        return float((self.recv_ts - self.ts).total_seconds())


@dataclass(frozen=True, slots=True)
class FeedGap:
    """A break in continuity — emitted into the stream so downstream can act on it.

    ``symbol is None`` means feed-wide (disconnect / reconnect); otherwise the break is
    scoped to one instrument (sequence skip / staleness)."""

    symbol: Symbol | None
    reason: GapReason
    ts: pd.Timestamp
    last_event_ts: pd.Timestamp | None = None
    expected_seq: int | None = None
    received_seq: int | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "ts", _utc(self.ts))
        if self.last_event_ts is not None:
            object.__setattr__(self, "last_event_ts", _utc(self.last_event_ts))

    @property
    def missing_count(self) -> int | None:
        """How many venue messages were skipped, when sequence numbers say so."""
        if self.expected_seq is None or self.received_seq is None:
            return None
        return int(self.received_seq) - int(self.expected_seq)

    @property
    def stale_sec(self) -> float | None:
        """Silence duration for a staleness gap; ``None`` when there is no baseline."""
        if self.last_event_ts is None:
            return None
        return float((self.ts - self.last_event_ts).total_seconds())


@dataclass(frozen=True, slots=True)
class DroppedEvent:
    """An event the sequencer refused. Counted and emitted — never silently discarded."""

    symbol: Symbol
    reason: DropReason
    ts: pd.Timestamp
    last_ts: pd.Timestamp | None = None
    seq: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ts", _utc(self.ts))
        if self.last_ts is not None:
            object.__setattr__(self, "last_ts", _utc(self.last_ts))


#: Events that carry market data.
MarketEvent: TypeAlias = TradeTick | QuoteTick
#: Everything a :class:`~quant.data.feed.base.LiveFeed` can yield.
FeedEvent: TypeAlias = TradeTick | QuoteTick | FeedGap | DroppedEvent


# --------------------------------------------------------------------- converters


def _require_cols(frame: pd.DataFrame, cols: list[str]) -> None:
    missing = [c for c in cols if c not in frame.columns]
    if missing:
        raise ValueError(f"frame is missing columns {missing}; expected {cols}")


def trades_to_frame(events: Iterable[TradeTick]) -> pd.DataFrame:
    """Trade events → the canonical ``TICK_COLS`` frame (no second schema)."""
    rows = list(events)
    if not rows:
        return empty_ticks()
    return pd.DataFrame(
        {
            "ts": pd.to_datetime([e.ts for e in rows], utc=True),
            "price": [float(e.price) for e in rows],
            "size": [float(e.size) for e in rows],
            "side": [str(e.side) for e in rows],
        },
        columns=TICK_COLS,
    )


def quotes_to_frame(events: Iterable[QuoteTick]) -> pd.DataFrame:
    """Quote events → the canonical ``LOB_COLS`` frame."""
    rows = list(events)
    if not rows:
        return empty_lob()
    return pd.DataFrame(
        {
            "ts": pd.to_datetime([e.ts for e in rows], utc=True),
            "bid_px": [float(e.bid_px) for e in rows],
            "bid_sz": [float(e.bid_sz) for e in rows],
            "ask_px": [float(e.ask_px) for e in rows],
            "ask_sz": [float(e.ask_sz) for e in rows],
        },
        columns=LOB_COLS,
    )


def trades_from_frame(
    symbol: Symbol,
    frame: pd.DataFrame,
    *,
    recv_ts: pd.Series | None = None,
) -> list[TradeTick]:
    """``TICK_COLS`` frame → trade events. ``recv_ts`` stays ``None`` unless supplied.

    Recorded ticks carry no local receive clock; leaving ``recv_ts`` unset is the honest
    encoding of "we do not know when this would have arrived"."""
    _require_cols(frame, TICK_COLS)
    stamps = pd.to_datetime(frame["ts"], utc=True)
    recv = pd.to_datetime(recv_ts, utc=True) if recv_ts is not None else None
    out: list[TradeTick] = []
    for i, (_, row) in enumerate(frame.iterrows()):
        out.append(
            TradeTick(
                symbol=symbol,
                ts=stamps.iloc[i],
                price=float(row["price"]),
                size=float(row["size"]),
                side=str(row["side"]),
                recv_ts=None if recv is None else recv.iloc[i],
                seq=None if "seq" not in frame.columns or pd.isna(row["seq"]) else int(row["seq"]),
            )
        )
    return out


def quotes_from_frame(
    symbol: Symbol,
    frame: pd.DataFrame,
    *,
    recv_ts: pd.Series | None = None,
) -> list[QuoteTick]:
    """``LOB_COLS`` frame → quote events."""
    _require_cols(frame, LOB_COLS)
    stamps = pd.to_datetime(frame["ts"], utc=True)
    recv = pd.to_datetime(recv_ts, utc=True) if recv_ts is not None else None
    out: list[QuoteTick] = []
    for i, (_, row) in enumerate(frame.iterrows()):
        out.append(
            QuoteTick(
                symbol=symbol,
                ts=stamps.iloc[i],
                bid_px=float(row["bid_px"]),
                bid_sz=float(row["bid_sz"]),
                ask_px=float(row["ask_px"]),
                ask_sz=float(row["ask_sz"]),
                recv_ts=None if recv is None else recv.iloc[i],
                seq=None if "seq" not in frame.columns or pd.isna(row["seq"]) else int(row["seq"]),
            )
        )
    return out
