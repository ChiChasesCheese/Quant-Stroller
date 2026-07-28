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


@dataclass(frozen=True, slots=True)
class DecisionMoment:
    """One wall-clock moment at which a book decides, derived rather than declared."""

    field: str  #: the ``mark_fields`` entry this moment realises ("open" / "close")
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


def decision_moments(spec: TradableBook) -> list[DecisionMoment]:
    """The wall-clock moments ``spec`` trades at.

    ``mark_fields`` says WHICH session points ("open" / "close"); the market yaml says WHEN.
    Neither belongs in strategy code, and a book that marks only on the close gets exactly one
    moment -- scheduling an exit for it would invent a trade the measured book never made."""
    session = market_config(spec.market)["session"]
    tz = ZoneInfo(str(session["timezone"]))
    open_at = dt.datetime.combine(dt.date.today(), _hhmm(str(session["regular_open"])))
    close_at = dt.datetime.combine(dt.date.today(), _hhmm(str(session["regular_close"])))

    moments: list[DecisionMoment] = []
    for field in spec.mark_fields:
        if field == "open":
            moments.append(DecisionMoment("open", (open_at + EXIT_INSET).time(), tz))
        elif field == "close":
            moments.append(DecisionMoment("close", (close_at - ENTRY_INSET).time(), tz))
        else:
            raise ValueError(
                f"mark field {field!r} has no session anchor; a moment that cannot be placed on "
                f"the clock cannot be traded live, and inventing one would run a book the "
                f"backtest never measured"
            )
    return moments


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
