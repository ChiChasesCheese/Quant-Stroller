"""Cadence — the rebalance-frequency ladder as a first-class config axis (qs-lve.12).

Spec: ``docs/architecture/live-and-event-driven.md`` §4 (frequency ladder: day → minute → second → tick).

A book's *cadence* is the one knob that decides three things at once, so they can
never drift apart:

==========  ====================  =========================  ====================
cadence     live engine path      annualization (per year)   session edges
==========  ====================  =========================  ====================
``daily``   cron reconcile-tick   market's trading sessions  n/a (a bar IS a day)
``minute``  event-driven          real tradeable minutes     RTH mask
``second``  event-driven          minutes x 60               RTH mask
``tick``    event-driven          **none — raises**          RTH mask
==========  ====================  =========================  ====================

Three deliberate refusals, each pinned by a test:

1. **Daily is not forced onto an event loop.** A cross-sectional daily book computes
   weights at the close and reconciles — the cron ``LiveEngine`` tick is the right
   shape for it, so ``daily`` keeps it unchanged.
2. **Intraday annualization is derived, never assumed.** ``365*24*60`` is a lie for
   a venue that closes: a US minute book has 97_740 tradeable minutes a year, not
   525_600. Crypto (24/7) genuinely does have 525_600 — the factor differs by ~5.4x
   for the *same* cadence, which is exactly why it has to come from the calendar.
3. **Tick has no annualization factor.** Ticks arrive irregularly; "ticks per year"
   is not derivable from any calendar, so we raise instead of guessing.

This module resolves the decision; it does not rewrite any engine. ``qs-lve.17``
reads :class:`CadencePlan` to configure a Nautilus ``TradingNode``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from quant.config_markets import (
    CADENCE_VALUES,
    DEFAULT_CADENCE_VALUE,
    normalize_cadence,
)
from quant.core.clock import (
    daily_periods_per_year,
    session_mask,
    trading_minutes_per_year,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

# Coarse -> fine. The tuple IS the ordering (str's lexicographic order is meaningless
# here). Single-sourced from the schema module — see the note there on why the
# vocabulary lives down there and the behaviour up here.
_LADDER: tuple[str, ...] = CADENCE_VALUES

# The ``time_bars`` frequency each tier implies. ``tick`` maps to NO time bar: it is the
# raw event stream, and tick/volume bars are a different clock chosen per strategy.
_BAR_FREQ: dict[str, str | None] = {
    "daily": "1D",
    "minute": "1min",
    "second": "1s",
    "tick": None,
}


class CadenceAnnualizationError(ValueError):
    """No honest ``periods_per_year`` exists for this cadence x market combination."""


class Cadence(StrEnum):
    """The four rungs of the frequency ladder, coarse to fine."""

    DAILY = "daily"
    MINUTE = "minute"
    SECOND = "second"
    TICK = "tick"

    @classmethod
    def parse(cls, value: str | Cadence) -> Cadence:
        """Coerce config input to a cadence, rejecting anything not on the ladder."""
        if isinstance(value, Cadence):
            return value
        return cls(normalize_cadence(value))

    @property
    def rank(self) -> int:
        """Position on the ladder — 0 = daily (coarsest), 3 = tick (finest)."""
        return _LADDER.index(self.value)

    @property
    def is_intraday(self) -> bool:
        """True for every tier below daily (the ones that go event-driven)."""
        return self is not Cadence.DAILY

    @property
    def bar_freq(self) -> str | None:
        """``quant.data.tick.aggregate.time_bars`` frequency, or ``None`` for tick."""
        return _BAR_FREQ[self.value]

    def __lt__(self, other: object) -> bool:
        return self.rank < _require_cadence(other, "<").rank

    def __le__(self, other: object) -> bool:
        return self.rank <= _require_cadence(other, "<=").rank

    def __gt__(self, other: object) -> bool:
        return self.rank > _require_cadence(other, ">").rank

    def __ge__(self, other: object) -> bool:
        return self.rank >= _require_cadence(other, ">=").rank


def _require_cadence(other: object, op: str) -> Cadence:
    """Refuse ordering against a bare string.

    ``Cadence`` inherits ``str``, so ``Cadence.DAILY < "minute"`` would otherwise
    silently answer with LEXICOGRAPHIC order ("daily" < "minute" -> True, but
    "second" < "tick" -> True while "minute" < "second" is also True by accident).
    Ladder order and alphabetical order agreeing by luck is not a contract.
    """
    if isinstance(other, Cadence):
        return other
    raise TypeError(
        f"cannot order Cadence {op} {type(other).__name__} — "
        f"parse it first (Cadence.parse({other!r}))"
    )


DEFAULT_CADENCE = Cadence(DEFAULT_CADENCE_VALUE)
"""What a market/book that declares nothing gets — every book predating qs-lve.12."""


class EnginePath(StrEnum):
    """Which live engine a cadence resolves to. Exactly two — we never double-open."""

    RECONCILE_TICK = "reconcile_tick"
    """The existing cron ``LiveEngine`` / ``LiveHeartbeat`` reconcile tick (unchanged)."""

    EVENT_DRIVEN = "event_driven"
    """``Strategy.supports_events()`` / ``on_bar`` (qs-lve.9); TradingNode in qs-lve.17."""


def engine_path(cadence: str | Cadence) -> EnginePath:
    """Which live engine drives this cadence.

    Daily stays on the cron reconcile-tick: a cross-sectional daily book computes
    weights at the close and reconciles broker positions, which is exactly that
    loop's shape. Everything finer needs to react to events as they land.
    """
    return (
        EnginePath.RECONCILE_TICK
        if Cadence.parse(cadence) is Cadence.DAILY
        else EnginePath.EVENT_DRIVEN
    )


def session_aware_for(cadence: str | Cadence) -> bool:
    """Whether the research/backtest path must mask cross-session returns.

    ``VectorEngine(session_aware=True)`` exists so an overnight/weekend gap is not
    booked as an intraday return. A daily bar IS the session, so daily is False.
    """
    return Cadence.parse(cadence).is_intraday


def periods_per_year(cadence: str | Cadence, calendar: str) -> int:
    """Annualization factor for ``cadence`` on ``calendar`` — derived, never guessed.

    ``daily`` delegates unchanged to :func:`quant.core.clock.daily_periods_per_year`
    (XNYS 252, XSHG ~242, 24x7 365, 24x5 252, unknown -> 252), so no existing daily
    number moves. ``minute``/``second`` come from
    :func:`quant.core.clock.trading_minutes_per_year` — the real tradeable minutes of
    a representative year, midday breaks and half sessions included.

    Raises :class:`CadenceAnnualizationError` when no honest factor exists: for
    ``tick`` (irregular arrivals — annualize on the bar cadence you actually sample
    at, or supply a measured tick rate) and for an intraday cadence on a calendar we
    cannot resolve (daily's 252 fallback has no intraday analogue).
    """
    parsed = Cadence.parse(cadence)
    if parsed is Cadence.TICK:
        raise CadenceAnnualizationError(
            "cadence 'tick' has no calendar-derived periods_per_year: ticks arrive "
            "irregularly, so 'ticks per year' is a property of the tape, not of the "
            f"calendar ({calendar!r}). Annualize on the bar cadence you sample at "
            "(minute/second), or pass a measured tick rate explicitly."
        )
    if parsed is Cadence.DAILY:
        return daily_periods_per_year(calendar)
    try:
        minutes = trading_minutes_per_year(calendar)
    except Exception as exc:  # unknown/unparseable calendar code
        raise CadenceAnnualizationError(
            f"cannot derive an intraday periods_per_year for calendar {calendar!r}: "
            "no session schedule is available, and a guessed session length is a "
            "fabricated Sharpe. Add the market's exchange_calendars code (or 24x7/24x5) "
            "to its config/markets/<market>.yaml."
        ) from exc
    return minutes if parsed is Cadence.MINUTE else minutes * 60


def market_cadence(market: str) -> Cadence:
    """The cadence declared by ``config/markets/<market>.yaml`` (default ``daily``)."""
    from quant.config import market_config

    declared = market_config(market).get("cadence")
    return DEFAULT_CADENCE if declared is None else Cadence.parse(declared)


def resolve_cadence(market: str, *, override: str | Cadence | None = None) -> Cadence:
    """Resolve the cadence for a book on ``market``.

    **Precedence** (most specific wins): an explicit book-level ``override``
    (``BookSpec.cadence``) > the market yaml's ``cadence:`` > :data:`DEFAULT_CADENCE`.
    A market declares what its venue's default rhythm is; a book may run finer than
    its market's default (an intraday overlay on a daily-default equity market), so
    the book is allowed the last word.
    """
    if override is not None:
        return Cadence.parse(override)
    return market_cadence(market)


def cadence_session_mask(
    index: pd.DatetimeIndex,
    cadence: str | Cadence,
    *,
    market: str,
    extended: bool = False,
) -> pd.Series:
    """Boolean mask over ``index``: which bars fall inside a tradeable session.

    Delegates to :func:`quant.core.clock.session_mask` (the one calendar
    implementation) with the market yaml's ``session:`` block, so extended-hours
    bounds are read from config rather than re-declared here. Daily is all-True:
    a daily bar already IS a session, and masking it by minute-of-day is meaningless.
    """
    import pandas as pd

    from quant.config import market_config

    parsed = Cadence.parse(cadence)
    if not session_aware_for(parsed):
        return pd.Series(True, index=index)
    cfg = market_config(market)
    session = cfg.get("session") or {}
    return session_mask(
        index,
        str(cfg.get("calendar", "")),
        extended=extended,
        extended_open=session.get("extended_open"),
        extended_close=session.get("extended_close"),
        timezone=session.get("timezone"),
    )


@dataclass(frozen=True)
class CadencePlan:
    """The resolved cadence decision — one object the rest of the stack reads.

    Produced by :meth:`resolve`; consumed by the backtest annualization, by the
    session mask, and (qs-lve.17) by the TradingNode wrapper to pick its subscription
    and trigger frequency. Frozen: a resolved decision must not drift mid-run.
    """

    market: str
    cadence: Cadence
    calendar: str
    engine_path: EnginePath
    bar_freq: str | None
    session_aware: bool
    periods_per_year: int | None
    """``None`` means "no honest factor exists" (tick) — never 0, never a guess."""

    @classmethod
    def resolve(cls, market: str, *, cadence: str | Cadence | None = None) -> CadencePlan:
        """Resolve ``market`` (+ optional book-level override) into a full decision."""
        from quant.config import market_config

        parsed = resolve_cadence(market, override=cadence)
        calendar = str(market_config(market).get("calendar", ""))
        return cls(
            market=market,
            cadence=parsed,
            calendar=calendar,
            engine_path=engine_path(parsed),
            bar_freq=parsed.bar_freq,
            session_aware=session_aware_for(parsed),
            periods_per_year=(
                None if parsed is Cadence.TICK else periods_per_year(parsed, calendar)
            ),
        )

    def require_periods_per_year(self) -> int:
        """The annualization factor, or raise if this cadence honestly has none."""
        if self.periods_per_year is None:
            return periods_per_year(self.cadence, self.calendar)  # raises, with the reason
        return self.periods_per_year
