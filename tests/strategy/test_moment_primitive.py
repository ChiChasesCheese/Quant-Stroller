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
"""

from __future__ import annotations

import pytest


def test_a_session_anchor_names_when_not_which_bar_field() -> None:
    """``SessionAnchor.OPEN`` is a statement about the trading day. "open" as a bar field is
    one rendering of it, and a tick feed has no such field at all."""
    from quant.strategy.contract import SessionAnchor

    assert {a.value for a in SessionAnchor} == {"open", "close"}


def test_moments_realise_into_bar_fields_for_a_bar_engine() -> None:
    """The daily replay still needs field names, so the mapping stays -- but it is now derived
    FROM the declaration rather than being it."""
    from quant.papertrack.books import overnight_etf_book
    from quant.strategy.contract import bar_fields_for, moments_of

    spec = overnight_etf_book()
    moments = moments_of(spec)

    assert [m.anchor.value for m in moments] == ["open", "close"]
    assert bar_fields_for(moments) == ("open", "close")


def test_a_book_declaring_moments_directly_needs_no_mark_fields() -> None:
    """The direction the codebase is moving in: declare the decision, let the engine render it.

    A book written this way can run on daily bars today and on ticks later with no change,
    because nothing in it mentions bars."""
    from quant.strategy.contract import SessionAnchor, moments_from_anchors

    moments = moments_from_anchors("us.stock", (SessionAnchor.CLOSE,))

    assert len(moments) == 1
    assert moments[0].anchor is SessionAnchor.CLOSE
    assert (moments[0].at.hour, moments[0].at.minute) == (15, 55)


def test_the_two_declarations_agree_so_migration_cannot_silently_change_a_book() -> None:
    """The property that makes the inversion safe to do incrementally. If deriving moments from
    mark_fields disagreed with declaring them directly, migrating a book would silently move
    when it trades -- the exact class of bug this whole contract exists to prevent."""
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
    from quant.strategy.contract import SessionAnchor, moments_from_anchors

    with pytest.raises(ValueError, match="session"):
        moments_from_anchors("crypto.spot", (SessionAnchor.OPEN,))
