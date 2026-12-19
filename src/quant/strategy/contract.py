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

``ENTRY_INSET`` / ``EXIT_INSET`` are execution facts rather than strategy: an order sent AT the
close does not fill at the close, and one sent at the opening bell chases the auction print that
sets the open. They are the DEFAULT inset a bare anchor gets (``moments_from_anchors`` -- the
``mark_fields``-derived fallback path); a book that declares a :class:`SessionMoment` directly
picks its own ``inset`` value instead of inheriting one from a hidden anchor->inset table.

**ADR-0011 (qs-ohjv): moments are the primitive, ``Cadence`` is a constructor.** Two shapes of
*timer* moment live here -- :class:`SessionMoment` (anchor + inset on a wall-clock session) and
:class:`PeriodicMoment` (a fixed ``every`` interval, in-session or 24x7). Both compile straight
to a Nautilus ``Clock.set_timer`` call (:mod:`quant.strategy.book_strategy`); nothing here
invents a second scheduler. ``EventMoment`` (reactive, tick/quote-driven) is a third, genuinely
different shape -- ADR-0011 deliberately does NOT land it in this ticket (its ``throttle`` cost
model is still an open gate, ``qs-uci7``); ``TimerMoment`` is exactly the two shapes below.

**The inset bug this ticket fixes.** Before this change, ``moments_from_anchors`` hard-coded
``OPEN -> EXIT_INSET`` / ``CLOSE -> ENTRY_INSET`` in the shared constructor -- baking
``overnight_etf_book``'s own direction (close = entry, open = exit) into a function every
market/book was supposed to share. A book with the OPPOSITE direction (enter at the open, exit
at the close -- the shape ``qs-uci7``'s minute book will most likely need) would have silently
received the WRONG inset value with zero test coverage. ``inset`` is now a field
:class:`SessionMoment` itself carries; ``moments_from_anchors``/``session_moment`` still applies
the old anchor->default mapping ONLY as a default for the bare-anchor (``mark_fields``-derived)
path -- a book that constructs its own ``SessionMoment`` picks any inset it wants.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Container
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from quant.config import market_config
from quant.strategy._tradable_seal import _SEAL, _Seal

if TYPE_CHECKING:
    # Type-only: quant.core.cadence is imported lazily at call time inside
    # moments_from_cadence() (see its docstring for why — an unconditional top-level import
    # here would be harmless today but signals the wrong dependency direction to a reader).
    from quant.core.cadence import Cadence


@runtime_checkable
class TradableBook(Protocol):
    """What the contract needs from a book -- and nothing more.

    Structural rather than nominal on purpose: importing ``BookSpec`` here would make the
    strategy tier depend on papertrack and put a cycle in the module graph, for the sake of two
    attributes. It also keeps the contract honest about its actual requirement: any object that
    names a market and declares its session mark points can be placed on a clock. See
    ``CONTEXT.md``'s "Protocol cycle-breaking" entry for the general pattern (one of four instances listed
    there) and why a Protocol rather than ``Any``/a merged Protocol."""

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
class SessionMoment:
    """One wall-clock moment, anchored to a trading session, at which a book decides.

    ``inset`` (ADR-0011 decision 1) is THIS moment's own field, not something re-derived from
    ``anchor`` -- that is the fix for the bug this ticket found: the old shared constructor
    hard-coded ``OPEN -> EXIT_INSET`` / ``CLOSE -> ENTRY_INSET``, which happened to match
    ``overnight_etf_book``'s direction (close = entry, open = exit) and would have silently
    handed the WRONG inset to a book with the opposite direction. ``inset`` defaults to zero
    (an un-nudged construction, e.g. a hand-built test fixture); :func:`session_moment` is the
    market-aware constructor that applies the anchor's conventional default when a caller does
    not pick one explicitly.
    """

    anchor: SessionAnchor  #: the session point this realises
    field: str  #: bar field a BAR engine renders it as — an implementation detail, not the decl
    at: dt.time  #: exchange-local time (inset already applied)
    tz: ZoneInfo  #: the exchange's timezone, from the market config
    inset: dt.timedelta = dt.timedelta(0)  #: how far inside the boundary ``at`` sits

    @property
    def interval(self) -> dt.timedelta:
        """The timer's repeat interval — a session anchor recurs once every trading day."""
        return dt.timedelta(days=1)

    def next_utc(self, *, now: dt.datetime | None = None) -> dt.datetime:
        """The next UTC instant at which this moment occurs.

        Rolls to tomorrow once it has passed, so a timer armed after the fact waits instead of
        firing immediately and trading at the wrong moment."""
        local = (now or dt.datetime.now(dt.UTC)).astimezone(self.tz)
        fire = local.replace(hour=self.at.hour, minute=self.at.minute, second=0, microsecond=0)
        if fire <= local:
            fire += dt.timedelta(days=1)
        return fire.astimezone(dt.UTC)


#: Backwards-compatible name (ADR-0011): pre-ticket code imports ``DecisionMoment`` positionally
#: (``DecisionMoment(anchor, field, at, tz)``) — an alias, not a subclass, so that keeps working
#: unchanged rather than becoming a second, drifting definition of the same four fields.
DecisionMoment = SessionMoment


@dataclass(frozen=True, slots=True)
class PeriodicMoment:
    """A book decides every ``every``, inside a trading session or around the clock (ADR-0011).

    The shape a session anchor cannot express: "every 5 minutes", or a 24x7 market (crypto) that
    has no open/close to anchor to at all. ``within="session"`` needs a market with a real
    session (compiled with the session's own open/close as the timer's bounds — see
    :mod:`quant.strategy.book_strategy`); ``within="24x7"`` needs no session and works on any
    market, which is what finally gives a market like ``crypto.spot`` (no ``regular_open`` /
    ``regular_close`` to anchor a :class:`SessionMoment` to) a periodic moment it CAN use --
    :class:`SessionMoment` on such a market keeps refusing, on purpose (see
    :func:`session_moment`): a market genuinely has no open/close to anchor to, and inventing one
    would run a book the backtest never measured. ``PeriodicMoment`` sidesteps the question by
    never asking the market for a session in the first place.

    Deliberately has no ``inset`` field (unlike :class:`SessionMoment`): a periodic timer's own
    ``every`` already IS the spacing that would otherwise need softening, and zero registered
    book uses this shape yet — adding an unused knob ahead of a real need is exactly the kind of
    premature parameter this repo's "three times" rule declines to guess at.
    """

    every: dt.timedelta  #: the repeat interval
    within: str = "session"  #: "session" (bounded by market open/close) | "24x7" (unbounded)

    def __post_init__(self) -> None:
        if self.every <= dt.timedelta(0):
            raise ValueError(f"PeriodicMoment.every must be positive, got {self.every!r}")
        if self.within not in ("session", "24x7"):
            raise ValueError(
                f"PeriodicMoment.within must be 'session' or '24x7', got {self.within!r}"
            )

    @property
    def interval(self) -> dt.timedelta:
        return self.every


#: The two TIMER-shaped moments (ADR-0011 decision 1): both compile to a single Nautilus
#: ``Clock.set_timer`` call and both have a meaningful ``next_utc()``/interval. ``EventMoment``
#: (reactive, subscription-driven -- no ``Clock`` involved, ``throttle`` still an open cost-model
#: gate per ``qs-uci7``) is a genuinely different shape and is NOT landed by this ticket; ADR-0011
#: §2 table two is the record of why forcing it into this union would be the wrong abstraction.
TimerMoment = SessionMoment | PeriodicMoment


def _hhmm(value: str) -> dt.time:
    hh, mm = value.split(":")
    return dt.time(int(hh), int(mm))


def _session_bounds(market: str) -> tuple[dt.datetime, dt.datetime, ZoneInfo]:
    """Today's (open, close) as naive exchange-local datetimes, plus the exchange tz.

    Shared by :func:`session_moment` and the ``SessionMoment``-shaped construction inside
    :func:`moments_from_cadence` — one place reads the market yaml's session block, so a market
    with no ``regular_open``/``regular_close`` (crypto.spot) refuses the same way everywhere."""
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
    return open_at, close_at, tz


def session_bounds_utc(market: str) -> tuple[dt.datetime, dt.datetime]:
    """Today's (open, close) as UTC-aware instants — the session bounds a ``PeriodicMoment``
    compiles to as ``Clock.set_timer``'s ``start_time``/``stop_time`` when ``within="session"``
    (:mod:`quant.strategy.book_strategy`), so the timer's own native window clips a periodic
    book to RTH without either side rebuilding an RTH mask (ADR-0011 decision 4). Raises the
    same way :func:`session_moment` does for a market with no regular session."""
    open_at, close_at, tz = _session_bounds(market)
    return open_at.replace(tzinfo=tz).astimezone(dt.UTC), close_at.replace(tzinfo=tz).astimezone(
        dt.UTC
    )


def session_moment(
    market: str, anchor: SessionAnchor, *, inset: dt.timedelta | None = None
) -> SessionMoment:
    """Place ONE session anchor on ``market``'s clock — the market-aware ``SessionMoment``
    constructor a book calls directly when it declares its own ``moments`` (ADR-0011 §9).

    ``inset=None`` (default) applies the anchor's conventional default (``OPEN -> EXIT_INSET``,
    ``CLOSE -> ENTRY_INSET`` — the values every book before this ticket implicitly got); passing
    an explicit ``inset`` overrides it, e.g. a book that decides to ENTER at the open passes
    ``inset=ENTRY_INSET`` there instead of inheriting the exit value. The arithmetic DIRECTION
    (add after an open, subtract before a close) stays anchor-driven regardless — a moment cannot
    fire before the exchange opens or after it has closed, so that half is physical, not a book's
    judgement call; only the MAGNITUDE (which named constant, or any other timedelta) is."""
    open_at, close_at, tz = _session_bounds(market)
    if anchor is SessionAnchor.OPEN:
        resolved = inset if inset is not None else EXIT_INSET
        return SessionMoment(anchor, "open", (open_at + resolved).time(), tz, resolved)
    resolved = inset if inset is not None else ENTRY_INSET
    return SessionMoment(anchor, "close", (close_at - resolved).time(), tz, resolved)


def moments_from_anchors(market: str, anchors: tuple[SessionAnchor, ...]) -> list[SessionMoment]:
    """Place session anchors on the clock using the market's own session config.

    The ``mark_fields``-derived fallback path (:func:`moments_of`): a book that only declares
    ``mark_fields`` (never ``moments``) gets each anchor's CONVENTIONAL default inset via
    :func:`session_moment` — unchanged behavior from before this ticket, preserved exactly so
    ``moments_of`` disagreeing with a direct ``moments`` declaration would be a real regression,
    not an expected difference."""
    return [session_moment(market, anchor) for anchor in anchors]


def moments_of(spec: TradableBook) -> list[SessionMoment | PeriodicMoment]:
    """A book's decision moments, however it declares them.

    Prefers an explicit ``moments`` declaration (returned as-is: a book that builds its own
    :class:`SessionMoment`/:class:`PeriodicMoment` objects, e.g. via :func:`session_moment`, IS
    the source of truth already — there is nothing left to re-derive). Falls back to deriving
    anchors from ``mark_fields`` so an object that only ever declared ``mark_fields`` (no
    ``moments`` field at all) keeps working unchanged. The fallback is the migration path, not
    the design -- and a test asserts the two agree, because if they did not, migrating a book
    would silently move when it trades."""
    declared = getattr(spec, "moments", None)
    if declared:
        return list(declared)
    try:
        anchors = tuple(SessionAnchor(f) for f in spec.mark_fields)
    except ValueError:
        raise ValueError(
            f"mark fields {spec.mark_fields!r} contain one with no session anchor; a moment that "
            f"cannot be placed on the clock cannot be traded live, and inventing one would run a "
            f"book the backtest never measured"
        ) from None
    out: list[SessionMoment | PeriodicMoment] = list(moments_from_anchors(spec.market, anchors))
    return out


def bar_fields_for(moments: list[SessionMoment | PeriodicMoment]) -> tuple[str, ...]:
    """How a BAR engine renders these moments. Derived, so it can never disagree.

    Defined ONLY when every moment is a :class:`SessionMoment` (ADR-0011 decision 3's honest
    capability boundary): a ``PeriodicMoment``/``EventMoment`` declaration has no single OHLC bar
    field it corresponds to (a "every 15 minutes" moment is not "the close" or "the open" of
    anything) — raising here rather than guessing is what makes ``BookSpec.mark_fields`` a safe
    derived property instead of a silent lie for a book that has moved past bar fields."""
    non_session = [m for m in moments if not isinstance(m, SessionMoment)]
    if non_session:
        raise ValueError(
            f"mark_fields has no definition for {non_session!r} — a PeriodicMoment/EventMoment "
            f"has no single OHLC bar field it renders as (ADR-0011 decision 3); a book that "
            f"declares one has moved past ``mark_fields`` and must not read it"
        )
    return tuple(m.field for m in moments if isinstance(m, SessionMoment))


def moments_from_cadence(
    cadence: Cadence | str, market: str
) -> tuple[SessionMoment | PeriodicMoment, ...]:
    """``Cadence`` downgraded to a moments constructor (ADR-0011 decision 2).

    ``Cadence`` used to be a second, parallel description of WHEN a book decides (``daily`` /
    ``minute`` / ``second`` / ``tick``), living in :mod:`quant.core.cadence` and never crossing
    paths with the moment primitives here. This is the one function that translates the old
    4-rung vocabulary into the new primitive, so a caller still holding a bare ``Cadence`` (e.g.
    ``config/markets/*.yaml``'s ``cadence:`` key) has a path onto ``BookSpec.moments`` without
    the two models drifting independently. Lives HERE rather than in ``quant.core.cadence``
    because :class:`SessionMoment`/:class:`PeriodicMoment` are strategy-tier types —
    ``quant.core`` importing them would put ``quant.core -> quant.strategy -> quant.core`` in the
    module graph, which ``uv run lint-imports``'s acyclic-siblings contract forbids; ``Cadence``
    itself stays a core-tier concept, only ever consumed FROM the strategy tier (an already-legal
    edge — see ``quant.strategy.book_strategy``/``adapter.py``), never the reverse.

    ``daily`` -> one ``SessionMoment(CLOSE)`` (matches every book on the ladder today).
    ``minute``/``second`` -> one ``PeriodicMoment(every=Δ, within=...)`` — ``within`` follows the
    market's own ``calendar:`` (``24x7`` -> ``"24x7"``, anything else -> ``"session"``), a strict
    generalization of the old per-tier lookup table (``every=1min``/``every=1s`` are the two
    points the old ``MINUTE``/``SECOND`` rungs pinned; ``every=timedelta(minutes=5)`` is a shape
    the old table could never express, exactly the gap ADR-0011 §2 table one calls out).
    ``tick`` -> raises: ticks are irregular, reactive arrivals — ``EventMoment``'s shape, not a
    ``TimerMoment``'s, and ``EventMoment`` is explicitly not landed by this ticket.
    """
    from quant.core.cadence import Cadence

    parsed = Cadence.parse(cadence)
    if parsed is Cadence.DAILY:
        return (session_moment(market, SessionAnchor.CLOSE),)
    if parsed is Cadence.TICK:
        raise ValueError(
            "cadence 'tick' has no TimerMoment shape: ticks arrive irregularly (reactive, not "
            "on a repeating timer) — that is EventMoment's shape, and ADR-0011 explicitly does "
            "not land EventMoment in this ticket (its throttle cost model is still an open gate, "
            "qs-uci7); construct one directly once that lands, not through this constructor"
        )
    every = {
        Cadence.MINUTE: dt.timedelta(minutes=1),
        Cadence.SECOND: dt.timedelta(seconds=1),
    }[parsed]
    calendar = str(market_config(market).get("calendar", ""))
    within = "24x7" if calendar == "24x7" else "session"
    return (PeriodicMoment(every=every, within=within),)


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
    moments: tuple[SessionMoment | PeriodicMoment, ...]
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
