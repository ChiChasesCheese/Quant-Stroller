"""PaperOptionsBroker keeps the old `avg_price` on a flip, and this new short leg is then priced
into collateral (qs-9f45).

`PaperOptionsBroker._upsert` (`src/quant/broker/paper_options.py:492-496`) is a **verbatim copy**
of the defect in `PaperBroker._upsert_position` (qs-7hjy), down to the misleading comment:

    avg = (
        existing.avg_price  # shrinking keeps the entry price
        if existing.qty * qty_delta < 0
        else (existing.avg_price * existing.qty + fill_price * qty_delta) / new_qty
    )

The comment says shrinking (reducing), and keeping `avg_price` on a reduction is indeed **right**
-- the surviving leg's cost basis is unchanged. The problem is that the condition
`existing.qty * qty_delta < 0` is equally true for a **flip**: after selling 15 against a long
+10, the old long leg has been closed and a brand-new short leg is opened at the fill price, so
the old average price means nothing to it.

The criterion must tell **three** cells apart, not just look at the sign -- a fix of "stamp the
fill price whenever the sign flips" would turn the claim green while breaking the
pure-reduction cell:

| case | expected `avg_price` |
|---|---|
| same-direction add | weighted average |
| pure reduction | keep the old average (the surviving leg's cost basis is unchanged) |
| flip | `fill_price` (the old leg is closed, the new leg opens at the fill price) |

The distinguishing point is `abs(qty_delta) > abs(existing.qty)`, not `existing.qty * qty_delta <
0`.

## Why the options side has one more layer

`_margin_of` (:448) sums only the legs with `pos.qty < 0`, and when pricing takes
`pos.market_price if pos.market_price is not None else pos.avg_price` -- **falling back to
`avg_price`**. And a flip is exactly the action that "produces a short leg". So a short leg
carrying the old long entry price, when the mark is missing, would be **collateralised at the
buy price**; the under-reserved margin flows through `margin_used()` / `free_collateral()` into
`_check_liquidation` and pushes the liquidation line outward. This file pins that cell as an
assertion too, not merely narrates it.

**But this fallback branch is unreachable today** (see the control `test_e_...`): in `_upsert`,
`mark = self._mark_price(symbol) or fill_price` is always a float, and `submit` requires a quote
first, so a leg produced by a flip through the fill path **never has** `market_price` None, and
`_margin_of` reads the mark. The two conditions "a flip dirties avg_price" and "market_price is
None" **do not coexist** on today's public API. `test_b_` pins the contract of that fallback
branch (it is the defect's amplifier; once fixed it stays correct even if the mark is missing),
and does not claim that margin is already under-reserved today.

The probe makes the **fill price != mark** throughout: buys fill at the ask, sells at the bid,
while `market_price` is the mid. A probe that wrongly reads `market_price` therefore answers
wrong, and cannot be "right by accident" (the lesson of qs-ge8a).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from quant.broker.paper_options import PaperOptionsBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType, Position

CALL = Symbol.parse("crypto.option.BTC-28MAR25-100000-C")
BEFORE = datetime(2025, 3, 1, tzinfo=UTC)

#: Index fixed, so settlement-ccy price = coin premium * 100_000 (contract_size=1).
_INDEX = 100_000.0

# Quote 1: mid 0.0410 -> mark 4100; buys fill at ask 4200, sells at bid 4000.
_BID_A, _ASK_A = 0.0400, 0.0420
_MARK_A, _BUY_A, _SELL_A = 4100.0, 4200.0, 4000.0
# Quote 2: mid 0.0810 -> mark 8100; buys fill at ask 8200, sells at bid 8000.
_BID_B, _ASK_B = 0.0800, 0.0820
_MARK_B, _BUY_B, _SELL_B = 8100.0, 8200.0, 8000.0

#: Plenty of cash, so that the cash/margin gate of `_fill_at` does not block the fill -- this probe
#: does not measure that gate.
_CASH = 10_000_000.0


def _broker() -> PaperOptionsBroker:
    return PaperOptionsBroker(initial_cash=_CASH, now=BEFORE)


def _quote(broker: PaperOptionsBroker, bid: float, ask: float) -> None:
    broker.set_quote(CALL, bid=bid, ask=ask, underlying=_INDEX)


def _trade(broker: PaperOptionsBroker, side: OrderSide, qty: float, tag: str) -> None:
    order = Order(client_id=tag, symbol=CALL, side=side, type=OrderType.MARKET, qty=qty)
    filled = broker.submit(order)
    assert filled.status.value == "filled", f"{tag} did not fill: {filled.status}"


def _long_10_at_quote_a() -> PaperOptionsBroker:
    """Open a +10 long leg, filled at 4200 (ask), mark 4100 (mid)."""
    broker = _broker()
    _quote(broker, _BID_A, _ASK_A)
    _trade(broker, OrderSide.BUY, 10.0, "open-long")
    return broker


def _only_position(broker: PaperOptionsBroker) -> Position:
    positions = broker.positions()
    assert len(positions) == 1, f"expected exactly one position, got {positions}"
    return positions[0]


def test_a_reversal_reprices_the_new_leg_at_the_fill() -> None:
    """Core contract: after a flip, the position's `avg_price` is the fill price at which the new
    leg was opened.

    Both directions are asserted -- they take the same branch, so if one is broken the other must be
    too.

    When the ticket was filed this was committed with `xfail(strict=True)` (commit 02633e21,
    red); after the fix an XPASS forced the marker to be removed, and since then it is a
    permanent regression guard.
    """
    # long -> short: +10 @4200, sell 15 @8000 => -5 @8000
    long_to_short = _long_10_at_quote_a()
    _quote(long_to_short, _BID_B, _ASK_B)
    _trade(long_to_short, OrderSide.SELL, 15.0, "flip-to-short")
    flipped_short = _only_position(long_to_short)

    assert flipped_short.qty == pytest.approx(-5.0)
    assert flipped_short.avg_price == pytest.approx(_SELL_B), (
        f"every contract of the post-flip short leg was sold at {_SELL_B}, yet it carries avg_price={flipped_short.avg_price}"
    )

    # short -> long: -10 @4000, buy 15 @8200 => +5 @8200
    short_to_long = _broker()
    _quote(short_to_long, _BID_A, _ASK_A)
    _trade(short_to_long, OrderSide.SELL, 10.0, "open-short")
    _quote(short_to_long, _BID_B, _ASK_B)
    _trade(short_to_long, OrderSide.BUY, 15.0, "flip-to-long")
    flipped_long = _only_position(short_to_long)

    assert flipped_long.qty == pytest.approx(5.0)
    assert flipped_long.avg_price == pytest.approx(_BUY_B), (
        f"every contract of the post-flip long leg was bought at {_BUY_B}, yet it carries avg_price={flipped_long.avg_price}"
    )


def test_b_a_reversed_short_is_collateralized_at_the_new_legs_price() -> None:
    """The **consequence** cell of the defect: collateral must not be computed from the entry price
    of a long leg that has already been closed.

    This ticket does not touch the `_margin_of` formula (`pct * notional + mark liability`); what
    is measured here is **the price fed into it**. Wipe the mark, forcing it down the
    documented `avg_price` fallback branch:

    - correct `avg_price` after the flip = 8000 -> 0.15 * 500_000 + 5 * 8000 = **115_000**
    - `avg_price` under the defect = 4200 -> 0.15 * 500_000 + 5 * 4200 = **96_000** (19_000 too
      little reserved)

    This fallback branch is unreachable on today's fill path (`test_e_` is that control), so what
    it pins is the contract "stays correct even if the mark is missing" -- after the fix,
    avg_price is the new leg's fill price, so the two pricing paths give margin of the same
    order of magnitude, and the fallback is no longer an amplifier.

    When the ticket was filed this was committed with `xfail(strict=True)` (commit 02633e21,
    red); after the fix an XPASS forced the marker to be removed, and since then it is a
    permanent regression guard.
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.SELL, 15.0, "flip-to-short")

    # Wipe the mark, forcing _margin_of down the `else pos.avg_price` branch.
    broker._positions = {
        key: pos.model_copy(update={"market_price": None}) for key, pos in broker._positions.items()
    }

    notional = 5.0 * _INDEX  # contract_size=1
    expected = broker.short_margin_pct * notional + 5.0 * _SELL_B
    under_the_bug = broker.short_margin_pct * notional + 5.0 * _BUY_A
    assert under_the_bug < expected  # the defect's direction: reserves too little, not too much

    assert broker.margin_used() == pytest.approx(expected), (
        f"the short leg produced by the flip must be collateralised at its own fill price {_SELL_B}; "
        f"computing from the old long entry price {_BUY_A} would reserve {expected - under_the_bug:.0f} too little"
    )


def test_c_a_pure_reduction_keeps_the_surviving_legs_cost_positive_control() -> None:
    """Positive control 1 (**green today, must stay green**): a pure reduction keeps the old average
    price.

    This one targets a **fake fix**: changing the whole `existing.qty * qty_delta < 0` branch to
    `avg = fill_price` would turn the two claims above green at once while breaking this cell --
    the cost basis of the surviving +7 contracts did not become 8000 because 3 were sold.
    Without this control, "the claim turned green" does not mean "fixed correctly".
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.SELL, 3.0, "shrink")
    position = _only_position(broker)

    assert position.qty == pytest.approx(7.0)
    assert position.avg_price == pytest.approx(_BUY_A), (
        "a reduction does not change the surviving leg's cost basis; this cell was right before qs-9f45, and fixing the flip must not break it"
    )


def test_d_adding_to_a_leg_still_weight_averages_positive_control() -> None:
    """Positive control 2 (**green today, must stay green**): a same-direction add is still a
    weighted average.

    Targets a cruder fake fix: just delete the branch and always use `avg = fill_price`. The
    claim above would also turn green, and this cell would go from 6200 to 8200.
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.BUY, 10.0, "add")
    position = _only_position(broker)

    expected = (_BUY_A * 10.0 + _BUY_B * 10.0) / 20.0  # 6200
    assert position.qty == pytest.approx(20.0)
    assert position.avg_price == pytest.approx(expected)


def test_e_todays_fill_path_always_stamps_a_mark_positive_control() -> None:
    """Positive control 3 (**the reachable one**): on today's fill path the margin is mark-driven
    and not dirtied.

    This is also this ticket's **impact receipt**: in `_upsert`, `mark = self._mark_price(symbol)
    or fill_price` is always a float, so a leg produced by a flip never has `market_price` None,
    and `_margin_of` reads the mark 8100 rather than `avg_price`. Hence:

    - `margin_used()` = 0.15 * 500_000 + 5 * 8100 = 115_500, **the same before and after the fix**;
    - the recorded margin/equity numbers do not change because of this ticket (only `avg_price` and
      `unrealized_pnl` change).

    It is also a guard: if someone makes `_upsert` stop stamping the mark, this goes off together
    with `test_b_`.
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.SELL, 15.0, "flip-to-short")
    position = _only_position(broker)

    assert position.market_price is not None, (
        "the fill path must stamp the mark, otherwise the fallback branch comes alive"
    )
    assert position.market_price == pytest.approx(_MARK_B)
    assert broker.margin_used() == pytest.approx(
        broker.short_margin_pct * 5.0 * _INDEX + 5.0 * _MARK_B
    )


def test_f_the_probe_reads_avg_price_not_the_mark_positive_control() -> None:
    """Positive control 4 (**distinguishability**): the probe really reads `avg_price`, and it is
    distinguishable from the mark.

    Right after opening, `avg_price` must be the **fill price** 4200 (ask), not the
    `market_price` 4100 (mid). A probe that wrongly reads `market_price` fails here -- this is
    "give it a known answer and see whether it gets it right". It also pins that the 8000
    asserted by the flip claim is indeed not equal to the mark of 8100 at the time, so it cannot
    be "right by accidentally reading the mark".
    """
    broker = _long_10_at_quote_a()
    position = _only_position(broker)

    assert position.market_price == pytest.approx(_MARK_A)
    assert position.avg_price == pytest.approx(_BUY_A)
    assert position.avg_price != pytest.approx(position.market_price)
    assert abs(_SELL_B - _MARK_B) > 1.0


def test_g_the_shared_position_math_says_a_flip_reprices_at_the_fill_positive_control() -> None:
    """Positive control 5 (**the expectation is not made up by me**): the repo's own average-price
    helper's verdict on the three cells.

    `quant.broker._position_math.apply_fill` (the shared implementation that qs-6yyk.16
    converged from three verbatim copies, one of which was the repo's former resident position
    keeper `PositionState.apply`, qs-lve.14, now retired) is the semantics both paper brokers
    use. Feed it the same series of fills: flip -> `avg = fill_price`, pure reduction -> keep
    the old average. So what the above asks of `PaperOptionsBroker` is exactly the semantics the
    repo has already written down and that both brokers use -- this control also proves that
    the assertion shape "flip avg == fill" is **satisfiable**, and not a detector that can never
    answer correctly. qs-7hjy already fixed `PaperBroker` under the same criterion; this ticket
    is the other half of the same rule.
    """
    from quant.broker._position_math import apply_fill

    flipped_qty, flipped_avg = apply_fill(0.0, 0.0, 10.0, _BUY_A)
    assert flipped_avg == pytest.approx(_BUY_A)
    flipped_qty, flipped_avg = apply_fill(flipped_qty, flipped_avg, -15.0, _SELL_B)
    assert flipped_qty == pytest.approx(-5.0)
    assert flipped_avg == pytest.approx(_SELL_B), (
        "helper: a flip reopens the new leg at the fill price"
    )

    shrunk_qty, shrunk_avg = apply_fill(0.0, 0.0, 10.0, _BUY_A)
    shrunk_qty, shrunk_avg = apply_fill(shrunk_qty, shrunk_avg, -3.0, _SELL_B)
    assert shrunk_qty == pytest.approx(7.0)
    assert shrunk_avg == pytest.approx(_BUY_A), (
        "helper: a reduction keeps the surviving leg's cost basis"
    )
