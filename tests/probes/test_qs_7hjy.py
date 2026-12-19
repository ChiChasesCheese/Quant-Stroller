"""PaperBroker keeps the old `avg_price` on a flip, stamping the new leg with a price the venue
never quoted (qs-7hjy).

`PaperBroker._upsert_position` (`src/quant/broker/paper.py:314-315`) tells the branches apart by
**sign** only:

    if existing.qty * qty_delta < 0:
        avg = existing.avg_price  # shrinking

The comment says shrinking (reducing), and keeping `avg_price` on a reduction is indeed
**right** -- the surviving leg's cost basis is unchanged. The problem is that this condition is
equally true for a **flip**: after selling 150 against a long +100, the old long leg has been
closed and a brand-new short leg is opened at the fill price, so the old average price means
nothing to it. The short -50 then carries on with `avg_price=10.1`, although every share of it
was filled at 19.8.

The repo's own average-price helper (`quant.broker._position_math.apply_fill`, the shared
implementation that qs-6yyk.16 converged from three verbatim copies, one of which was the
repo's former resident position keeper `PositionState.apply`, qs-lve.14, now retired) gives
the verdict "flipped past flat -> `avg = fill_price`" on the same thing -- so this is not a
dispute between two acceptable conventions; PaperBroker is **inconsistent** with the semantics
the repo has already written down.

The criterion must tell **three** cells apart, not just look at the sign -- a fix of "stamp the
fill price whenever the sign flips" would turn the claim below green while breaking the
pure-reduction cell:

| case | expected `avg_price` |
|---|---|
| same-direction add | weighted average |
| pure reduction | keep the old average (the surviving leg's cost basis is unchanged) |
| flip | `fill_price` (the old leg is closed, the new leg opens at the fill price) |

The distinguishing point is `abs(qty_delta) > abs(existing.qty)`, not `existing.qty * qty_delta <
0`.

The probe uses **`slippage_bps=100`** throughout, so the fill price != the mark (buy 10 ->
10.1, sell 20 -> 19.8). This is deliberate: if the fill price happened to equal the mark, a
probe that wrongly reads `market_price` would also "answer correctly", and then it would keep
measuring something else (the lesson of qs-ge8a).
"""

from __future__ import annotations

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Position

SYM = Symbol.parse("us.stock.AAPL")

# slippage_bps=100 -> 1% -> buys cost 1% more, sells get 1% less; the fill price necessarily differs
# from the mark.
_SLIP_BPS = 100.0
_BUY_AT_10 = 10.0 * 1.01  # 10.1
_SELL_AT_20 = 20.0 * 0.99  # 19.8
_BUY_AT_20 = 20.0 * 1.01  # 20.2
_BUY_AT_5 = 5.0 * 1.01  # 5.05


def _broker() -> PaperBroker:
    return PaperBroker(initial_cash=1_000_000.0, slippage_bps=_SLIP_BPS)


def _long_100_at_10() -> PaperBroker:
    """Open a +100 long leg, filled at 10.1 (mark 10 + 1% slippage)."""
    broker = _broker()
    broker.set_mark(SYM, 10.0)
    broker.market_buy(SYM, 100.0, "open-long")
    return broker


def _only_position(broker: PaperBroker) -> Position:
    positions = broker.positions()
    assert len(positions) == 1, f"expected exactly one position, got {positions}"
    return positions[0]


def test_a_reversal_reprices_the_new_leg_at_the_fill() -> None:
    """Core contract: after a flip, the position's `avg_price` is the fill price at which the new
    leg was opened.

    Both directions are asserted -- they take the same branch, so if one is broken the other must be
    too.

    When the ticket was filed this was committed with `xfail(strict=True)` (commit 620e1805,
    red); after the fix an XPASS forced the marker to be removed, and since then it is a
    permanent regression guard.
    """
    # long -> short: +100 @10.1, sell 150 @19.8 => -50 @19.8
    long_to_short = _long_100_at_10()
    long_to_short.set_mark(SYM, 20.0)
    long_to_short.market_sell(SYM, 150.0, "flip-to-short")
    flipped_short = _only_position(long_to_short)

    assert flipped_short.qty == pytest.approx(-50.0)
    assert flipped_short.avg_price == pytest.approx(_SELL_AT_20), (
        f"every share of the post-flip short leg was filled at {_SELL_AT_20}, "
        f"yet it carries avg_price={flipped_short.avg_price}"
    )

    # short -> long: -100 @9.9, buy 250 @5.05 => +150 @5.05
    short_to_long = _broker()
    short_to_long.set_mark(SYM, 10.0)
    short_to_long.market_sell(SYM, 100.0, "open-short")
    short_to_long.set_mark(SYM, 5.0)
    short_to_long.market_buy(SYM, 250.0, "flip-to-long")
    flipped_long = _only_position(short_to_long)

    assert flipped_long.qty == pytest.approx(150.0)
    assert flipped_long.avg_price == pytest.approx(_BUY_AT_5), (
        f"every share of the post-flip long leg was filled at {_BUY_AT_5}, yet it carries avg_price={flipped_long.avg_price}"
    )


def test_a_pure_reduction_keeps_the_surviving_legs_cost_positive_control() -> None:
    """Positive control 1 (**green today, must stay green**): a pure reduction keeps the old average
    price.

    This one targets a **fake fix**: changing the whole `existing.qty * qty_delta < 0` branch to
    `avg = fill_price` would turn the claim above green at once while breaking this cell -- the
    cost basis of the surviving +70 did not become 19.8 because 30 shares were sold. Without
    this control, "the claim turned green" does not mean "fixed correctly".
    """
    broker = _long_100_at_10()
    broker.set_mark(SYM, 20.0)
    broker.market_sell(SYM, 30.0, "shrink")
    position = _only_position(broker)

    assert position.qty == pytest.approx(70.0)
    assert position.avg_price == pytest.approx(_BUY_AT_10), (
        "a reduction does not change the surviving leg's cost basis; this cell was right before qs-7hjy, and fixing the flip must not break it"
    )


def test_adding_to_a_leg_still_weight_averages_positive_control() -> None:
    """Positive control 2 (**green today, must stay green**): a same-direction add is still a
    weighted average.

    Targets a cruder fake fix: just delete the branch and always use `avg = fill_price`. The
    claim above would also turn green, and this cell would go from 15.15 to 20.2.
    """
    broker = _long_100_at_10()
    broker.set_mark(SYM, 20.0)
    broker.market_buy(SYM, 100.0, "add")
    position = _only_position(broker)

    expected = (_BUY_AT_10 * 100.0 + _BUY_AT_20 * 100.0) / 200.0  # 15.15
    assert position.qty == pytest.approx(200.0)
    assert position.avg_price == pytest.approx(expected)


def test_the_probe_reads_avg_price_not_the_mark_positive_control() -> None:
    """Positive control 3 (**reachable**): the probe really reads `avg_price`, and it is
    distinguishable from the mark.

    Right after opening, `avg_price` must be the **fill price** 10.1, not the `market_price`
    10.0. A probe that wrongly reads `market_price` fails here -- this is "give it a known
    answer and see whether it gets it right". It also pins that the 19.8 asserted by the flip
    claim is indeed not equal to the mark of 20.0 at the time, so it cannot be "right by
    accidentally reading the mark".
    """
    broker = _long_100_at_10()
    position = _only_position(broker)

    assert position.market_price == pytest.approx(10.0)
    assert position.avg_price == pytest.approx(_BUY_AT_10)
    assert position.avg_price != pytest.approx(position.market_price)
    assert abs(_SELL_AT_20 - 20.0) > 0.1


def test_the_shared_position_math_says_a_flip_reprices_at_the_fill_positive_control() -> None:
    """Positive control 4 (**the expectation is not made up by me**): the repo's own average-price
    helper's verdict on the three cells.

    `quant.broker._position_math.apply_fill` is the shared implementation that qs-6yyk.16
    converged from three verbatim copies (including the repo's former resident position keeper
    `PositionState.apply`, qs-lve.14, now retired). Feed it the same series of fills: flip ->
    `avg = fill_price`, pure reduction -> keep the old average. So what the above asks of
    PaperBroker is exactly the semantics the repo has already written down and that both
    `PaperBroker`/`PaperOptionsBroker` use -- this control also proves that the assertion shape
    "flip avg == fill" is **satisfiable**, and not a detector that can never answer correctly.
    """
    from quant.broker._position_math import apply_fill

    flipped_qty, flipped_avg = apply_fill(0.0, 0.0, 100.0, _BUY_AT_10)
    assert flipped_avg == pytest.approx(_BUY_AT_10)
    flipped_qty, flipped_avg = apply_fill(flipped_qty, flipped_avg, -150.0, _SELL_AT_20)
    assert flipped_qty == pytest.approx(-50.0)
    assert flipped_avg == pytest.approx(_SELL_AT_20), (
        "helper: a flip reopens the new leg at the fill price"
    )

    shrunk_qty, shrunk_avg = apply_fill(0.0, 0.0, 100.0, _BUY_AT_10)
    shrunk_qty, shrunk_avg = apply_fill(shrunk_qty, shrunk_avg, -30.0, _SELL_AT_20)
    assert shrunk_qty == pytest.approx(70.0)
    assert shrunk_avg == pytest.approx(_BUY_AT_10), (
        "helper: a reduction keeps the surviving leg's cost basis"
    )
