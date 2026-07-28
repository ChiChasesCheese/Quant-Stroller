"""contract -- the seam between a backtested book and the live strategy that runs it.

The failure this exists to prevent is structural, not a bug. A book is measured as a
:class:`~quant.papertrack.spec.BookSpec` (``mark_fields=("open","close")`` means buy at the
close and sell at the next open), and then a live strategy gets written for it. If that
strategy carries its own idea of when to trade, the two forked the moment they were written --
and forked SILENTLY, because both run fine and only the paper track's drift ever whispers about
it. Measured 2026-07-27: a live node built that way traded on bar arrival and held through the
intraday session the measured book deliberately avoids.

How a desk avoids this is structure, not discipline: **one definition, three execution modes**.
The book declares WHICH session points it trades at; the market's own config says WHEN those
are; backtest, paper and live all derive from the pair. A strategy that restates ``09:30`` has
already left the calendar it is supposed to follow, and will keep trading the old hours through
an exchange schedule change with nothing failing.

``ENTRY_INSET`` / ``EXIT_INSET`` are the only judgement here, and they are execution facts
rather than strategy: an order sent AT the close does not fill at the close, and one sent at
the opening bell chases the auction print that sets the open.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Container
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from quant.config import market_config
from quant.strategy._tradable_seal import _SEAL, _Seal


@runtime_checkable
class TradableBook(Protocol):
    """What the contract needs from a book -- and nothing more.

    Structural rather than nominal on purpose: importing ``BookSpec`` here would make the
    strategy tier depend on papertrack and put a cycle in the module graph, for the sake of two
    attributes. It also keeps the contract honest about its actual requirement: any object that
    names a market and declares its session mark points can be placed on a clock."""

    @property
    def market(self) -> str: ...

    @property
    def mark_fields(self) -> tuple[str, ...]: ...


#: How far inside the session boundary each decision sits. Entering 5 minutes before the close
#: leaves room to fill at it; exiting 1 minute after the open lets the opening auction clear
#: first, so the exit is not chasing the print that defines the open it is measured against.
ENTRY_INSET = dt.timedelta(minutes=5)
EXIT_INSET = dt.timedelta(minutes=1)


class SessionAnchor(StrEnum):
    """WHEN a book decides, said in terms of the trading day rather than of bars.

    This is the inversion. ``mark_fields=("open","close")`` was a statement about BARS, so the
    live path had to reverse-engineer wall-clock times from it -- which works for daily bars and
    stops working the moment the same book runs on minute bars or ticks, because a tick has no
    "open field". An anchor is a fact about the session; each engine renders it its own way:

    ==============  ==========================================================
    daily bars      the bar field standing for it ("open" / "close")
    minute bars     the bar covering that minute
    ticks / live    the moment itself; price is whatever is quoted then
    ==============  ==========================================================

    One declaration, three realisations -- which is what lets a book move down the frequency
    ladder without being rewritten. Rewriting is what forked the live book from the measured
    one in the first place."""

    OPEN = "open"
    CLOSE = "close"


@dataclass(frozen=True, slots=True)
class DecisionMoment:
    """One wall-clock moment at which a book decides."""

    anchor: SessionAnchor  #: the session point this realises
    field: str  #: bar field a BAR engine renders it as — an implementation detail, not the decl
    at: dt.time  #: exchange-local time
    tz: ZoneInfo  #: the exchange's timezone, from the market config

    def next_utc(self, *, now: dt.datetime | None = None) -> dt.datetime:
        """The next UTC instant at which this moment occurs.

        Rolls to tomorrow once it has passed, so a timer armed after the fact waits instead of
        firing immediately and trading at the wrong moment."""
        local = (now or dt.datetime.now(dt.UTC)).astimezone(self.tz)
        fire = local.replace(hour=self.at.hour, minute=self.at.minute, second=0, microsecond=0)
        if fire <= local:
            fire += dt.timedelta(days=1)
        return fire.astimezone(dt.UTC)


def _hhmm(value: str) -> dt.time:
    hh, mm = value.split(":")
    return dt.time(int(hh), int(mm))


def moments_from_anchors(market: str, anchors: tuple[SessionAnchor, ...]) -> list[DecisionMoment]:
    """Place session anchors on the clock using the market's own session config.

    This is the primary construction: a book states WHEN it decides and this renders it. The
    market yaml is the only source of session times -- a strategy that restates 09:30 has
    already left the calendar it is supposed to follow."""
    session = market_config(market).get("session") or {}
    if not session.get("regular_open") or not session.get("regular_close"):
        raise ValueError(
            f"market {market!r} declares no regular session, so a session anchor cannot be "
            f"placed on a clock; a book that cannot be scheduled cannot reproduce the track it "
            f"was measured on"
        )
    tz = ZoneInfo(str(session["timezone"]))
    today = dt.date.today()
    open_at = dt.datetime.combine(today, _hhmm(str(session["regular_open"])))
    close_at = dt.datetime.combine(today, _hhmm(str(session["regular_close"])))

    out: list[DecisionMoment] = []
    for anchor in anchors:
        if anchor is SessionAnchor.OPEN:
            out.append(DecisionMoment(anchor, "open", (open_at + EXIT_INSET).time(), tz))
        else:
            out.append(DecisionMoment(anchor, "close", (close_at - ENTRY_INSET).time(), tz))
    return out


def moments_of(spec: TradableBook) -> list[DecisionMoment]:
    """A book's decision moments, however it declares them.

    Prefers an explicit ``moments`` declaration; falls back to deriving anchors from
    ``mark_fields`` so every existing book keeps working unchanged. The fallback is the
    migration path, not the design -- and a test asserts the two agree, because if they did not,
    migrating a book would silently move when it trades."""
    declared = getattr(spec, "moments", None)
    if declared:
        return moments_from_anchors(spec.market, tuple(SessionAnchor(a) for a in declared))
    try:
        anchors = tuple(SessionAnchor(f) for f in spec.mark_fields)
    except ValueError:
        raise ValueError(
            f"mark fields {spec.mark_fields!r} contain one with no session anchor; a moment that "
            f"cannot be placed on the clock cannot be traded live, and inventing one would run a "
            f"book the backtest never measured"
        ) from None
    return moments_from_anchors(spec.market, anchors)


def bar_fields_for(moments: list[DecisionMoment]) -> tuple[str, ...]:
    """How a BAR engine renders these moments. Derived, so it can never disagree."""
    return tuple(m.field for m in moments)


#: Backwards-compatible alias. ``moments_of`` is the name that says what it does now that the
#: declaration is the moment rather than the bar field.
decision_moments = moments_of


@dataclass(frozen=True, slots=True)
class TradableToken:
    """Proof that a book passed the book/live contract.

    A live node takes one of these rather than a raw spec, so a book that never went through
    :func:`certify_tradable` cannot be run -- not "will fail CI", cannot be constructed. CI is
    not in the loop at 3am when someone reaches for a raw spec to test something quickly; the
    constructor is.

    **Honest strength**: this is CI-strength, not compiler-strength. ``_SEAL`` lives in a
    module-private file guarded by an import-linter ``protected`` contract, so a determined
    caller can still reach it. The teeth are the runtime identity check plus that contract --
    enough to make the bypass deliberate and visible, which is the whole point."""

    spec: TradableBook
    moments: tuple[DecisionMoment, ...]
    _seal: _Seal

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise ValueError(
                "TradableToken carries a seal that only certify_tradable() can mint — it is "
                "proof a book passed the contract, and a token made by hand proves nothing."
            )


def certify_tradable(spec: TradableBook, *, sanctioned: Container[str]) -> TradableToken:
    """Check a book against the contract and mint proof, or refuse.

    Three checks, each guarding a different way a book reaches a broker without meaning to:

    * it is in the registry -- being well-formed is not being sanctioned, and a one-off spec
      that passes every mechanical check has still not been through whatever review put the
      others on the list;
    * it charges costs -- a frictionless spec is a mechanics test, and letting one trade is the
      most expensive mistake available here;
    * its moments can be placed on a clock -- a book that cannot be scheduled cannot reproduce
      the track it was measured on.
    """
    # `sanctioned` is INJECTED and required. Who is allowed to trade is papertrack's registry
    # to own, and importing it here -- even inside the function -- puts quant.strategy ->
    # quant.papertrack in the module graph and breaks the acyclic contract. The check needs a
    # set of names, not a package.
    name = getattr(spec, "name", None)
    if name not in sanctioned:
        raise ValueError(
            f"book {name!r} is not in BOOK_REGISTRY — the registry is the set of books allowed "
            f"near a broker, not a catalogue of everything that backtests"
        )
    slippage = float(getattr(spec, "slippage_bps", 0.0))
    fee = getattr(spec, "expected_fee_bps", None)
    if slippage <= 0.0 or (fee is not None and float(fee) <= 0.0):
        raise ValueError(
            f"book {name!r} charges no cost (slippage_bps={slippage}, expected_fee_bps={fee}) — "
            f"that is a frictionless mechanics test, not a tradable book"
        )
    return TradableToken(spec=spec, moments=tuple(decision_moments(spec)), _seal=_SEAL)
