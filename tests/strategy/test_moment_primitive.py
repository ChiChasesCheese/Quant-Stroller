"""Moments are the declaration; bar fields are one way to realise them.

The inversion matters because the old direction made cadence a SHAPE rather than a parameter.
A book said ``mark_fields=("open","close")`` -- a statement about BARS -- and the live path had
to reverse-engineer wall-clock times from it. That works for daily bars and stops working the
moment the same book runs on minute bars or ticks, because there is no "open field" of a tick.

Turned around, a book says WHEN it decides (session open, session close) and each engine
realises that its own way:

    daily bars    moment -> the bar field that stands for it ("open" / "close")
    minute bars   moment -> the bar covering that minute
    ticks / live  moment -> the moment itself; price is whatever is quoted then

One declaration, three realisations. The realisation is the engine's business, which is exactly
what lets a strategy move down the frequency ladder without being rewritten -- and rewriting is
what forked the live book from the measured one.

Backwards compatibility is deliberate: books that declare ``mark_fields`` keep working and
their moments are derived. The point is that moments become the thing everything else agrees
about, not that every book is rewritten today.

**qs-ohjv (ADR-0011) update.** This file predates the two-layer ``TimerMoment`` split
(:class:`~quant.strategy.contract.SessionMoment` / :class:`~quant.strategy.contract.PeriodicMoment`)
and the two registered books' migration off ``mark_fields`` onto declared ``moments``. Every
existing assertion below was re-examined against the new model rather than left alone by
default -- the per-test docstring says explicitly whether it changed and why, per the ticket's
own hard requirement not to silently loosen a pinned assertion. New tests cover what did not
exist before: ``PeriodicMoment``, the inset-declaration fix, and ``Cadence`` as a constructor.
"""

from __future__ import annotations

import datetime as dt

import pytest


def test_a_session_anchor_names_when_not_which_bar_field() -> None:
    """``SessionAnchor.OPEN`` is a statement about the trading day. "open" as a bar field is
    one rendering of it, and a tick feed has no such field at all.

    **Unchanged by qs-ohjv, and why.** ADR-0011 adds a SECOND axis to how a book can declare
    WHEN it decides (``PeriodicMoment.every`` -- "every 5 minutes", no anchor at all) but does
    NOT add a third member to ``SessionAnchor`` itself: an anchor is still exactly "the open" or
    "the close" of a session, nothing else claims to be one. ``PeriodicMoment``/``EventMoment``
    are a different SHAPE of moment entirely (see ``TimerMoment``'s docstring), not a third
    anchor value, so this set stays exactly ``{"open", "close"}``."""
    from quant.strategy.contract import SessionAnchor

    assert {a.value for a in SessionAnchor} == {"open", "close"}


def test_moments_realise_into_bar_fields_for_a_bar_engine() -> None:
    """The daily replay still needs field names, so the mapping stays -- but it is now derived
    FROM the declaration rather than being it.

    **Unchanged VALUE, changed PATH.** Before qs-ohjv, ``overnight_etf_book()`` had no
    ``moments`` field at all, so ``moments_of`` fell back to deriving anchors from
    ``mark_fields=("open","close")``. After the book migration (qs-ohjv), the same book declares
    ``moments`` directly (``SessionMoment(OPEN, inset=EXIT_INSET)``,
    ``SessionMoment(CLOSE, inset=ENTRY_INSET)``), so ``moments_of`` now returns the DECLARED
    tuple unchanged rather than re-deriving it -- a different code path inside ``moments_of``,
    but ``qs-x8s7``'s migration-safety-net requirement (this ticket's hard acceptance #1) is
    exactly that the two paths produce byte-identical output, so every value asserted here is
    unchanged: same anchors, same order, same bar fields."""
    from quant.papertrack.books import overnight_etf_book
    from quant.strategy.contract import bar_fields_for, moments_of

    spec = overnight_etf_book()
    moments = moments_of(spec)

    assert [m.anchor.value for m in moments] == ["open", "close"]
    assert bar_fields_for(moments) == ("open", "close")


def test_a_book_declaring_moments_directly_needs_no_mark_fields() -> None:
    """The direction the codebase is moving in: declare the decision, let the engine render it.

    A book written this way can run on daily bars today and on ticks later with no change,
    because nothing in it mentions bars.

    **Unchanged.** ``moments_from_anchors`` (the ``mark_fields``-derived fallback path's own
    constructor) keeps its exact pre-qs-ohjv arithmetic: a bare anchor with no explicit
    ``inset`` still gets the anchor's CONVENTIONAL default (``CLOSE -> ENTRY_INSET``, 5 minutes
    before 15:55 the market's raw close). This is deliberate, not an oversight: the inset bug
    this ticket fixes (see ``test_session_moment_inset_is_the_books_own_choice_not_the_anchors``
    below) is about a book being ABLE to override the default, not about the default itself
    changing -- every book that never asks for a specific inset must keep getting the same
    number it always did."""
    from quant.strategy.contract import SessionAnchor, moments_from_anchors

    moments = moments_from_anchors("us.stock", (SessionAnchor.CLOSE,))

    assert len(moments) == 1
    assert moments[0].anchor is SessionAnchor.CLOSE
    assert (moments[0].at.hour, moments[0].at.minute) == (15, 55)


def test_the_two_declarations_agree_so_migration_cannot_silently_change_a_book() -> None:
    """The property that makes the inversion safe to do incrementally.

    **Changed meaning, unchanged truth value (qs-ohjv's hard acceptance #1: the migration
    safety net).** Before this ticket, EVERY registered book fell back to deriving moments from
    ``mark_fields``, so ``derived`` and ``declared`` below were computed by the SAME code path
    called twice -- agreement was close to tautological. After the book migration, ``derived``
    (``moments_of(spec)``) returns the book's own DECLARED ``SessionMoment`` tuple directly
    (``overnight_etf_book`` explicitly set ``inset=EXIT_INSET``/``inset=ENTRY_INSET`` on its two
    moments -- see ``quant/papertrack/books.py``), while ``declared`` here is recomputed via the
    OLD fallback constructor's anchor-default insets (``moments_from_anchors`` applied to
    ``spec.mark_fields``, itself now DERIVED from the same declared moments -- see
    ``BookSpec.mark_fields``). These are now genuinely two different computations that HAPPEN TO
    agree because the two registered books' explicit insets were deliberately chosen to match
    the anchor defaults during migration (see the module docstring in ``books.py``). The
    assertion is exactly as strong as before, for a stronger reason: it no longer just checks
    that a function returns the same thing when called twice, it checks that a book's live
    declaration was not accidentally migrated to a DIFFERENT inset than the one it used to
    implicitly get."""
    from quant.papertrack.books import BOOK_REGISTRY
    from quant.strategy.contract import SessionAnchor, moments_from_anchors, moments_of

    for name, factory in sorted(BOOK_REGISTRY.items()):
        spec = factory()
        derived = moments_of(spec)
        declared = moments_from_anchors(
            spec.market, tuple(SessionAnchor(f) for f in spec.mark_fields)
        )
        assert derived == declared, f"{name}: deriving and declaring disagree"


def test_an_anchor_the_market_cannot_place_is_refused() -> None:
    """A market with no regular session cannot host a ``SessionMoment`` -- inventing an open/
    close it does not have would run a book the backtest never measured.

    **Unchanged.** ``PeriodicMoment`` is the new escape hatch for a session-less market like
    ``crypto.spot`` (see ``test_a_24x7_market_gets_a_periodic_moment_where_a_session_anchor_
    still_refuses`` below), but a ``SessionMoment``/``SessionAnchor`` on such a market keeps
    refusing exactly as before -- crypto genuinely has no open/close to anchor to, and that has
    not changed just because a DIFFERENT moment shape now has a path onto this market."""
    from quant.strategy.contract import SessionAnchor, moments_from_anchors

    with pytest.raises(ValueError, match="session"):
        moments_from_anchors("crypto.spot", (SessionAnchor.OPEN,))


# --------------------------------------------------------------------------------------------
# New in qs-ohjv (ADR-0011): TimerMoment's two shapes, the inset-declaration fix, and Cadence
# downgraded to a moments constructor.
# --------------------------------------------------------------------------------------------


def test_session_moment_inset_is_the_books_own_choice_not_the_anchors() -> None:
    """The inset bug this ticket fixes (ADR-0011 decision 1; notes hard-acceptance #1).

    Before this ticket, the shared constructor hard-coded ``OPEN -> EXIT_INSET`` /
    ``CLOSE -> ENTRY_INSET`` -- ``overnight_etf_book``'s own direction (close = entry, open =
    exit) baked into a function every market/book was supposed to share. A book with the
    OPPOSITE direction -- "enter AT the open" -- would have silently received EXIT_INSET's value
    (1 minute) instead of ENTRY_INSET's (5 minutes) with zero test coverage, because nothing
    ever asked an OPEN moment for anything other than the exit value.

    This constructs exactly that "enter at the open" moment and asserts it gets the inset it
    ASKED for, not the anchor's conventional default -- while the arithmetic DIRECTION (still
    added AFTER the open; a moment cannot fire before the exchange opens) stays anchor-driven,
    because that half is physical, not a book's judgement call.

    **Mutation-verified** (notes' hard-acceptance #1, "reference #586's mutation testing
    practice"): this assertion was confirmed to go RED under the pre-fix behavior by temporarily
    reverting ``session_moment`` to ignore its ``inset`` kwarg and always apply the old
    anchor->default mapping (``OPEN`` always -> ``EXIT_INSET``) -- with that reversion,
    ``enter_at_open.inset`` reads back as ``EXIT_INSET`` (1 minute), not the requested
    ``ENTRY_INSET`` (5 minutes), and the first assertion below fails. Reverted after
    confirming; not left in the tree as a toggle, since a real mutation-testing harness is not
    part of this repo's toolchain -- the confirmation is recorded here instead."""
    from quant.strategy.contract import ENTRY_INSET, EXIT_INSET, SessionAnchor, session_moment

    # Opposite direction from overnight_etf_book: this moment ENTERS at the open, so it asks
    # for ENTRY_INSET (5min) at an OPEN anchor -- the exact shape the old hard-coded mapping
    # could never produce (it always handed OPEN the EXIT value, no matter what a book wanted).
    enter_at_open = session_moment("us.stock", SessionAnchor.OPEN, inset=ENTRY_INSET)
    assert enter_at_open.inset == ENTRY_INSET

    # The bare-anchor default (no explicit inset -- the mark_fields-derived fallback shape)
    # still gets the OLD conventional value, unchanged.
    default_at_open = session_moment("us.stock", SessionAnchor.OPEN)
    assert default_at_open.inset == EXIT_INSET

    # us_stock.yaml: regular_open 09:30. EXIT_INSET (1min) -> 09:31; ENTRY_INSET (5min) -> 09:35.
    # Direction is identical (both AFTER the open -- physically required); only the requested
    # magnitude differs, which is exactly the bug fix: inset is the book's choice, not the
    # anchor's.
    assert default_at_open.at == dt.time(9, 31)
    assert enter_at_open.at == dt.time(9, 35)
    assert enter_at_open.at > default_at_open.at


def test_a_periodic_moment_needs_no_anchor_and_validates_its_own_shape() -> None:
    """``PeriodicMoment`` is the shape a ``SessionAnchor`` cannot express: "every N", not
    "at the open/close". No market lookup happens at construction -- it is market-agnostic until
    compiled (``quant.strategy.book_strategy``)."""
    from quant.strategy.contract import PeriodicMoment

    m = PeriodicMoment(every=dt.timedelta(minutes=5), within="session")
    assert m.interval == dt.timedelta(minutes=5)

    with pytest.raises(ValueError, match="within"):
        PeriodicMoment(every=dt.timedelta(minutes=1), within="nonsense")
    with pytest.raises(ValueError, match="every"):
        PeriodicMoment(every=dt.timedelta(0), within="session")


def test_a_24x7_market_gets_a_periodic_moment_where_a_session_anchor_still_refuses() -> None:
    """Item 5's crux: crypto.spot has no open/close, so ``SessionMoment`` keeps refusing it
    (unchanged, see ``test_an_anchor_the_market_cannot_place_is_refused`` above) -- but
    ``PeriodicMoment(within="24x7")`` never asks the market for a session in the first place, so
    it has a path onto exactly the market a ``SessionMoment`` cannot serve. This is the "no
    longer raises" ADR-0011 promises, scoped precisely: only for ``PeriodicMoment``, never for
    ``SessionMoment`` on the same market."""
    from quant.strategy.contract import PeriodicMoment

    # Construction alone never touches market config -- no raise, regardless of market.
    m = PeriodicMoment(every=dt.timedelta(minutes=1), within="24x7")
    assert m.within == "24x7"


def test_moments_from_cadence_is_the_new_constructor_daily_minute_second_tick() -> None:
    """ADR-0011 decision 2: ``Cadence`` downgraded to a moments constructor.

    ``daily`` -> one ``SessionMoment(CLOSE)`` (matches every book on the ladder today);
    ``minute``/``second`` -> one ``PeriodicMoment`` whose ``every`` is the exact old per-tier
    value (this is a strict generalization -- ``PeriodicMoment(every=timedelta(minutes=5))`` is
    a shape the old 4-rung table could never express, see ``quant.core.cadence``'s docstring);
    ``tick`` has no ``TimerMoment`` shape (irregular/reactive arrivals are ``EventMoment``'s
    shape, not landed by this ticket) and raises rather than guessing."""
    import quant.core.cadence as cadence_mod
    from quant.strategy.contract import PeriodicMoment, SessionMoment, moments_from_cadence

    daily = moments_from_cadence(cadence_mod.Cadence.DAILY, "us.stock")
    assert len(daily) == 1
    assert isinstance(daily[0], SessionMoment)
    assert daily[0].anchor.value == "close"

    minute = moments_from_cadence("minute", "us.stock")
    assert len(minute) == 1
    assert isinstance(minute[0], PeriodicMoment)
    assert minute[0].every == dt.timedelta(minutes=1)
    assert minute[0].within == "session"  # XNYS is not 24x7

    second = moments_from_cadence("second", "crypto.spot")
    assert isinstance(second[0], PeriodicMoment)
    assert second[0].every == dt.timedelta(seconds=1)
    assert second[0].within == "24x7"  # crypto.spot's calendar is 24x7

    with pytest.raises(ValueError, match="EventMoment"):
        moments_from_cadence("tick", "us.stock")


def test_decision_moment_is_a_backward_compatible_alias_for_session_moment() -> None:
    """ADR-0011: ``DecisionMoment`` did not need to be retired to keep the old name meaningful
    -- it is now literally ``SessionMoment`` (an alias, not a parallel definition), so code that
    still imports/constructs ``DecisionMoment`` positionally keeps working unchanged."""
    from zoneinfo import ZoneInfo

    from quant.strategy.contract import DecisionMoment, SessionAnchor, SessionMoment

    assert DecisionMoment is SessionMoment
    # Positional construction with no `inset` (the pre-ticket 4-field shape) still works --
    # `inset` defaults rather than being required, so nothing that built one this way breaks.
    m = DecisionMoment(SessionAnchor.CLOSE, "close", dt.time(15, 55), ZoneInfo("America/New_York"))
    assert m.inset == dt.timedelta(0)
