"""The contract must bind EVERY book, including ones written after this file.

A contract tested against a hand-written list of books is not a contract -- it is two examples.
The next book someone adds is covered by nothing, which is exactly how tonight's divergence got
in: the live strategy was new, so no test knew to look at it.

Binding it universally takes a registry (something that can answer "what books exist?") and a
test that enumerates it. Adding a book then either satisfies the contract or fails CI; there is
no third option where it quietly ships unchecked.

The registry is also what makes the OTHER two enforcement layers possible:

* ``.importlinter`` can forbid research code from reaching the execution layer directly, so a
  scout script physically cannot bypass the book abstraction to touch a broker;
* a live node can require a registered book rather than any object with the right attributes.
"""

from __future__ import annotations

import pytest

from quant.papertrack.books import BOOK_REGISTRY
from quant.strategy.contract import decision_moments


def test_the_registry_actually_contains_the_books() -> None:
    """A registry that silently lost a book would make every test below pass vacuously."""
    assert set(BOOK_REGISTRY) >= {"overnight_etf", "us_diversified"}
    assert all(callable(f) for f in BOOK_REGISTRY.values())


@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_declares_tradable_moments(name: str) -> None:
    """The universal form of the contract: any book that exists must be placeable on a clock.

    A book whose mark fields cannot be anchored to a session is one that cannot be traded live
    -- better to learn that when it is written than when someone tries to run it."""
    spec = BOOK_REGISTRY[name]()
    moments = decision_moments(spec)

    assert moments, f"{name} declares no decision moment"
    assert len(moments) == len(spec.mark_fields), (
        f"{name}: {len(spec.mark_fields)} mark fields but {len(moments)} moments — a book must "
        f"not gain or lose a trading moment on its way to live"
    )
    assert [m.field for m in moments] == list(spec.mark_fields), (
        f"{name}: moment order must follow the book's own session order"
    )


@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_names_a_market_that_exists(name: str) -> None:
    """``decision_moments`` reads the market's session config, so a book naming a market with no
    config would fail at live-start rather than at authoring time."""
    from quant.config import market_config

    spec = BOOK_REGISTRY[name]()
    assert market_config(spec.market)["session"], f"{name}: market {spec.market} has no session"


@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_charges_costs(name: str) -> None:
    """A book that reaches live having silently zeroed its costs is the single most expensive
    mistake available here. ``expected_fee_bps=0.0`` is legitimate ONLY for a frictionless
    mechanics test, which has no business being in the registry."""
    spec = BOOK_REGISTRY[name]()
    assert spec.expected_fee_bps is None or spec.expected_fee_bps > 0.0, (
        f"{name}: expected_fee_bps={spec.expected_fee_bps} — None resolves the market's measured "
        f"cost; an explicit 0.0 is a frictionless test, not a tradable book"
    )
    assert spec.slippage_bps > 0.0, f"{name}: slippage_bps must be positive for a live book"
