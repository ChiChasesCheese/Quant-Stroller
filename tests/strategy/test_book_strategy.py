"""BookStrategy -- the generic Nautilus strategy every registered book drives live (qs-wnok).

Retires ``tests/strategy/test_overnight_nautilus.py``. Of its five pinned properties, THREE
already live at the book layer and stayed there unchanged (``select_longs``'s positive-momentum
selection, its "no picks -> [] not equal-weight fallback", and its warm-up -> ``None``):

* ``test_close_tick_holds_only_names_with_positive_overnight_momentum``
* ``test_open_tick_always_flattens``
* ``test_close_tick_keeps_targets_during_warmup``

all in ``tests/papertrack/test_papertrack.py``, calling ``overnight_etf_book().target_weights``
directly -- the SAME function ``BookStrategy._decide`` now calls with zero reimplementation
(``overnight_etf.select_longs`` was a hand copy of exactly that closure; it is gone). The other
two -- "sizes off the account, not a constant" and "no price -> no order" -- migrate below,
against ``size_target`` (the tested seam ``BookStrategy._rebalance`` calls, itself a thin,
directly-testable name for the shared ``quant.portfolio.sizing.target_shares``).
"""

from __future__ import annotations

import importlib.util

import pytest

from quant.papertrack.books import BOOK_REGISTRY

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)
pytestmark = requires_nautilus


def test_target_qty_sizes_off_the_account_not_a_constant() -> None:
    """A hardcoded notional silently becomes the wrong fraction as soon as equity moves.

    Same numbers as the retired ``overnight_etf.target_qty`` test: ``gross=0.95``/``n_slots``
    are no longer BookStrategy's concern (they are baked into the WEIGHT ``target_weights``
    already returns), so the old ``gross/n_slots`` argument pair becomes one ``weight`` float --
    ``0.95/4`` and ``0.95/3`` below reproduce the exact same fractions the old test used."""
    from quant.strategy.book_strategy import size_target

    # 400k equity, weight 0.95/4 (== old gross=0.95, n_slots=4), 100/share -> 950 whole shares.
    assert size_target(equity=400_000.0, weight=0.95 / 4, price=100.0, lot=1.0) == 950
    assert size_target(equity=800_000.0, weight=0.95 / 4, price=100.0, lot=1.0) == 1900
    # Whole shares only, rounded DOWN: rounding up overdraws, and an overdrawn order is
    # rejected outright rather than partially filled.
    assert size_target(equity=400_000.0, weight=0.95 / 3, price=97.0, lot=1.0) == 1305


def test_no_price_means_no_order_rather_than_a_stale_one() -> None:
    from quant.strategy.book_strategy import size_target

    assert size_target(equity=400_000.0, weight=0.2375, price=0.0, lot=1.0) == 0
    # Strictly stronger than the retired test (which only ever exercised n_slots=0): a wiped
    # account must never size UP a position because the sign of `equity * weight` flipped back
    # positive -- see quant.portfolio.sizing.target_shares's docstring for the incident this
    # floor exists to prevent.
    assert size_target(equity=0.0, weight=0.2375, price=100.0, lot=1.0) == 0


@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_builds_a_book_strategy(name: str) -> None:
    """The universal form of the contract: ANY book that exists must be drivable by
    ``BookStrategy`` with zero per-book Nautilus code -- mirrors
    ``tests/strategy/test_contract_is_universal.py``'s pattern, so a book registered tomorrow is
    covered automatically instead of by nothing."""
    from nautilus_trader.model.data import BarType

    from quant.backtest.nautilus_engine import _instrument_for
    from quant.papertrack.books import certify_book
    from quant.strategy.book_strategy import BookStrategy

    spec = BOOK_REGISTRY[name]()
    token = certify_book(spec)
    instruments = {code: _instrument_for(f"{spec.market}.{code}") for code in spec.universe}
    bar_types = [BarType.from_str(f"{ins.id}-1-DAY-LAST-EXTERNAL") for ins in instruments.values()]
    venue = next(iter(instruments.values())).id.venue

    strategy = BookStrategy(token, bar_types=bar_types, venue=venue)

    assert strategy is not None
