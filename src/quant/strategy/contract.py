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
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from quant.config import market_config


@runtime_checkable
class TradableBook(Protocol):
    """What the contract needs from a book -- and nothing more.

    Structural rather than nominal on purpose: importing ``BookSpec`` here would make the
    strategy tier depend on papertrack and put a cycle in the module graph, for the sake of two
    attributes. It also keeps the contract honest about its actual requirement: any object that
    names a market and declares its session mark points can be placed on a clock."""

    market: str
    mark_fields: tuple[str, ...]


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
