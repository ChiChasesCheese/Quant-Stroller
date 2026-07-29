"""A live node must be unable to CONSTRUCT a book that has not passed the contract.

The registry + CI layer catches a non-conforming book when the suite runs. This layer makes it
un-runnable: the node takes a sealed token, and the only way to get one is through the check.
The difference matters at 3am when someone reaches for a raw BookSpec to test something
quickly -- CI is not in that loop, the constructor is.

Mirrors the battery seal (qs-kuuy.2): a module-private capability object plus a runtime
identity check, backed by an import-linter ``protected`` contract. CI-strength, not
compiler-strength -- a determined caller can still reach the private seal, and the docstring
says so rather than implying more than it delivers.
"""

from __future__ import annotations

import pytest


def test_a_registered_book_can_be_certified() -> None:
    from quant.papertrack.books import certify_book as certify_tradable
    from quant.papertrack.books import overnight_etf_book

    token = certify_tradable(overnight_etf_book())
    assert token.spec.name == "overnight_etf"
    assert [m.field for m in token.moments] == ["open", "close"]


def test_a_book_with_no_costs_cannot_be_certified() -> None:
    """A frictionless spec is a mechanics test. Letting one reach a broker is the single most
    expensive mistake available here, so it must fail at construction, not at review."""
    import dataclasses

    from quant.papertrack.books import certify_book as certify_tradable
    from quant.papertrack.books import overnight_etf_book

    free = dataclasses.replace(overnight_etf_book(), slippage_bps=0.0)
    with pytest.raises(ValueError, match="cost"):
        certify_tradable(free)


def test_a_book_whose_moments_cannot_be_placed_cannot_be_certified() -> None:
    """Changed by qs-ohjv (ADR-0011 decision 3): ``BookSpec.mark_fields`` is now derived FROM
    ``moments``, so it can no longer be hand-set to an invalid string via
    ``dataclasses.replace(spec, mark_fields=...)`` -- a real ``BookSpec`` cannot express this bad
    state any more (see ``test_strategy_contract.test_an_unanchorable_mark_field_is_refused...``
    for the fuller explanation). ``certify_tradable`` takes any structural
    :class:`~quant.strategy.contract.TradableBook`, though, not just ``BookSpec`` -- a stand-in
    with the same attributes still exercises the exact refusal path."""
    from types import SimpleNamespace

    from quant.papertrack.books import certify_book as certify_tradable

    odd = SimpleNamespace(
        name="overnight_etf",  # in BOOK_REGISTRY, so the sanction check passes first
        market="us.stock",
        mark_fields=("vwap",),
        slippage_bps=0.5,
        expected_fee_bps=1.0,
    )
    with pytest.raises(ValueError, match="session anchor"):
        certify_tradable(odd)


def test_the_token_cannot_be_forged_by_hand() -> None:
    """The teeth. Without this, ``TradableToken(spec, moments)`` in a hurry bypasses every
    check above and nothing notices."""
    from quant.papertrack.books import overnight_etf_book
    from quant.strategy.contract import TradableToken, decision_moments

    spec = overnight_etf_book()
    with pytest.raises(TypeError):
        TradableToken(spec=spec, moments=tuple(decision_moments(spec)))  # type: ignore[call-arg]

    with pytest.raises(ValueError, match="seal"):
        TradableToken(
            spec=spec,
            moments=tuple(decision_moments(spec)),
            _seal=object(),  # type: ignore[arg-type]
        )


def test_an_unregistered_book_is_refused_even_if_it_is_otherwise_valid() -> None:
    """Being well-formed is not the same as being sanctioned. The registry is the list of books
    allowed near a broker; a one-off spec that satisfies every mechanical check has still not
    been through whatever review put the others on the list."""
    import dataclasses

    from quant.papertrack.books import certify_book as certify_tradable
    from quant.papertrack.books import overnight_etf_book

    impostor = dataclasses.replace(overnight_etf_book(), name="not_registered")
    with pytest.raises(ValueError, match="registry"):
        certify_tradable(impostor)
