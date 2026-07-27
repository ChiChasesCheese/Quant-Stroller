"""One owner for every cross-modal panel field name and its LLM semantic card (qs-06b).

A *card* is the one-line prior an LLM proposer needs before it can write an economically
motivated formula over a field: unit, update cadence, PIT caveat, sign convention. It is not
documentation — it is prompt payload (``jungle.proposer._render_system``).

**Where cards live: on the provider class that emits the field.** Every provider in
:mod:`quant.alpha.providers` carries a ``CARDS: ClassVar[dict[str, str]]`` whose *keys are its
panel keys*. This module only aggregates them. That placement is the whole point of qs-06b:
the cards used to sit in a central dict inside ``jungle.proposer`` while the names were owned
by the providers, so renaming a panel key — or, far more common, adding a provider — left the
prompt describing a field nobody emits, or handed the model a bare name with no card at all.
The latter fails *silently*: :func:`card_for` falls back to a generic string and the proposal
comes back economically illiterate with nothing in the logs. At the time this module was
written, 12 of the 28 provider-emitted fields had drifted out of the old central dict.

Co-locating name and card means a rename is one edit in one class, and
``tests/alpha/test_field_catalog.py`` — which runs the providers and reads the panel keys they
*actually* emit — fails on the commit that introduces any new drift.

Macro is the one dynamic case: :class:`~quant.alpha.providers.MacroProvider` namespaces its
panels ``macro_<series_id>``, so its ``CARDS`` are keyed by the bare series id and
:func:`card_for` strips the prefix.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Protocol

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Iterable

_MACRO_PREFIX = "macro_"

_UNCARDED = "a supplied panel"
_UNCARDED_MACRO = (
    "macro regime level (PIT, lag-shifted then broadcast) — flat cross-sectionally, so its "
    "edge is in the INTERACTION with a per-name signal."
)


class _CardOwner(Protocol):
    """Structural type of a provider class that owns field cards."""

    CARDS: ClassVar[dict[str, str]]


@dataclass(frozen=True)
class Card:
    """A field's semantic card.

    ``carded`` is the honesty bit: ``False`` means no provider claims this name, and ``text``
    is only a generic placeholder. Callers that must not paper over a desync (the invariant
    test) branch on ``carded``; the prompt renderer just uses ``text``.
    """

    text: str
    carded: bool


def _owners() -> tuple[type[_CardOwner], ...]:
    """Provider classes with a FIXED field set, carrying cards keyed by their panel keys.

    Imported lazily: ``providers`` pulls in pandas and several data-tier modules, and the
    proposer must stay importable without paying for them at module import.
    ``MacroProvider`` is deliberately not here — see :func:`_macro_owner`.
    """
    from quant.alpha import providers as prov

    return (
        prov.FundamentalProvider,
        prov.GuidanceProvider,
        prov.MarginProvider,
        prov.BillboardProvider,
        prov.ShortInterestProvider,
        prov.LendingProvider,
        prov.SentimentProvider,
        prov.DividendProvider,
        prov.IssuanceProvider,
        prov.SearchTrendProvider,
    )


def _macro_owner() -> type[_CardOwner]:
    """``MacroProvider`` is handled apart from :func:`_owners` because it is the one provider
    whose panel keys are not fixed by the class: they are ``macro_<series_id>`` for whatever
    ``series_ids=`` a run configures, so its cards are keyed by the BARE series id."""
    from quant.alpha import providers as prov

    return prov.MacroProvider


def owner_of(field: str) -> type[_CardOwner] | None:
    """The provider class that owns ``field``'s card, or ``None`` if nobody does.

    Accepts a namespaced ``macro_<series_id>`` panel key as well as a bare card key.
    """
    for cls in _owners():
        if field in cls.CARDS:
            return cls
    macro = _macro_owner()
    if field.removeprefix(_MACRO_PREFIX) in macro.CARDS:
        return macro
    return None


def card_for(field: str) -> Card:
    """Semantic card for a panel key.

    ``macro_<series_id>`` keys fall back to the generic macro caveat when the series has no
    card of its own: the *shape* contract (broadcast, cross-sectionally flat) is still true and
    worth telling the model, but it is honestly reported as ``carded=False``.
    """
    for cls in _owners():
        text = cls.CARDS.get(field)
        if text is not None:
            return Card(text, carded=True)
    if field.startswith(_MACRO_PREFIX):
        text = _macro_owner().CARDS.get(field[len(_MACRO_PREFIX) :])
        return Card(text, carded=True) if text is not None else Card(_UNCARDED_MACRO, False)
    return Card(_UNCARDED, carded=False)


def known_fields() -> frozenset[str]:
    """Every panel key that has a card, namespaced the way providers emit it.

    Macro ids come back as ``macro_<id>`` so this set is directly comparable with the keys
    ``panels()`` returns.
    """
    names: set[str] = set()
    for cls in _owners():
        names |= set(cls.CARDS)
    names |= {f"{_MACRO_PREFIX}{sid}" for sid in _macro_owner().CARDS}
    return frozenset(names)


def render_cards(fields: Iterable[str]) -> str:
    """``"  field: card"`` lines, in the order given — the prompt's EXTRA FIELDS body."""
    return "\n".join(f"  {f}: {card_for(f).text}" for f in fields)


def macro_series_ids() -> frozenset[str]:
    """FRED series ids that carry a card.

    A function, not a constant: ``MacroProvider``'s panel keys are chosen per run
    (``series_ids=``), so unlike every other provider its field set is not fixed by the class.
    This is the subset the catalog can speak to; anything else still gets the shape caveat
    from :func:`card_for`.
    """
    return frozenset(_macro_owner().CARDS)
