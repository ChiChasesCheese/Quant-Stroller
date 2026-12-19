"""PaperOptionsBroker contract (qs-cob3) — mirrors tests/broker/test_broker_paper.py.

The adapter contract *is* this file. What matters is the three things a spot paper
broker gets structurally wrong about a written option: a short locks margin, the
contract expires and settles, and both legs of the round trip cross a real bid/ask.
Hermetic — no venue, no network, no keys.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from quant.broker.order_state import InFlightBarrierError
from quant.broker.paper import PaperBroker
from quant.broker.paper_options import OptionMarketDataError, PaperOptionsBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.broker_factory import resolve_brokers
from quant.execution.router import BrokerRouter

CALL = Symbol.parse("crypto.option.BTC-28MAR25-100000-C")
PUT = Symbol.parse("crypto.option.BTC-28MAR25-100000-P")
BEFORE = datetime(2025, 3, 1, tzinfo=UTC)
AFTER_EXPIRY = datetime(2025, 3, 28, 9, 0, tzinfo=UTC)


def _order(
    symbol: Symbol,
    side: OrderSide,
    qty: float,
    otype: OrderType = OrderType.MARKET,
    limit_price: float | None = None,
    post_only: bool = False,
) -> Order:
    return Order(
        client_id="t",
        symbol=symbol,
        side=side,
        type=otype,
        qty=qty,
        limit_price=limit_price,
        post_only=post_only,
    )


def _broker(cash: float = 100_000.0, **kw: object) -> PaperOptionsBroker:
    return PaperOptionsBroker(initial_cash=cash, now=BEFORE, **kw)  # type: ignore[arg-type]


# --------------------------------------------------------------- wiring / dispatch
def test_router_dispatches_crypto_option_to_options_broker() -> None:
    """BrokerRouter.for_symbol already dispatches on the Symbol prefix — the only work
    is that the options broker claims crypto.option and the cash PaperBroker does not."""
    spot = PaperBroker()
    opts = _broker()
    r = BrokerRouter([spot, opts])
    assert r.for_symbol(CALL) is opts
    assert r.for_symbol(Symbol.parse("us.stock.AAPL")) is spot
    assert not spot.supports(CALL)  # a cash venue must never claim a margined option


def test_broker_factory_paper_mode_returns_options_broker() -> None:
    (broker,) = resolve_brokers("crypto.option", mode="paper")
    assert isinstance(broker, PaperOptionsBroker)
    assert broker.supports(CALL)


def test_broker_factory_has_no_live_options_venue() -> None:
    """No Deribit adapter exists yet — sandbox/live must refuse, not fall back to paper."""
    from quant.execution.broker_factory import LiveBrokerConfigError

    with pytest.raises(LiveBrokerConfigError, match="no live broker adapter"):
        resolve_brokers("crypto.option", mode="sandbox")


def test_non_option_market_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="not an option market"):
        PaperOptionsBroker(market="crypto.spot")


# --------------------------------------------------------------- market data / units
def test_quote_requires_an_underlying_index() -> None:
    """Margin and settlement both key off the index; defaulting it to zero would price a
    written contract as free collateral."""
    b = _broker()
    with pytest.raises(OptionMarketDataError, match="no underlying index"):
        b.set_quote(CALL, bid=0.04, ask=0.05)


def test_premium_is_coin_quoted_and_reported_in_settlement_currency() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0))
    assert o.status == OrderStatus.FILLED
    # taker BUY lifts the ask: 0.06 BTC * 1 contract * $90k index
    assert o.avg_fill_price == pytest.approx(0.06 * 90_000.0)
    pos = b.positions()[0]
    assert pos.qty == 1.0
    assert pos.market_price == pytest.approx(0.05 * 90_000.0)  # marked at the mid


def test_crossing_the_spread_is_the_dominant_seller_friction() -> None:
    """Sell then buy back at an unchanged mid still loses the full spread + both fees —
    the cost the naked-carry diagnostic priced at zero."""
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    assert b.submit(_order(CALL, OrderSide.SELL, 1.0)).status == OrderStatus.FILLED
    assert b.submit(_order(CALL, OrderSide.BUY, 1.0)).status == OrderStatus.FILLED
    assert b.positions() == []
    spread = (0.06 - 0.04) * 90_000.0
    fees = 2 * 3 / 10_000.0 * 90_000.0  # 3 bps of the UNDERLYING notional, both sides
    assert b.account().cash == pytest.approx(100_000.0 - spread - fees)


def test_set_mark_synthesizes_a_spread_rather_than_a_free_mid() -> None:
    b = _broker(half_spread_pct=0.1)
    b.set_mark(CALL, 0.05, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0))
    assert o.avg_fill_price == pytest.approx(0.055 * 90_000.0)  # lifted the synthetic ask


# --------------------------------------------------------------- margin
def test_written_contract_locks_margin_and_caps_book_size() -> None:
    b = _broker(cash=20_000.0)
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    sold = b.submit(_order(CALL, OrderSide.SELL, 1.0))
    assert sold.status == OrderStatus.FILLED
    # 15% of $90k notional + the $4.5k mark liability (Deribit's "+ mark_price" term).
    assert b.margin_used() == pytest.approx(0.15 * 90_000.0 + 0.05 * 90_000.0)
    # cash 20k + 3600 premium (sold the bid) - 27 fee, less the 4500 mark liability.
    assert b.account().equity == pytest.approx(20_000.0 + 3_600.0 - 27.0 - 4_500.0)
    assert b.free_collateral() == pytest.approx(19_073.0 - 18_000.0)
    # A second contract cannot be sold: collateral, not cash, is the binding constraint.
    assert b.account().cash > 20_000.0  # premium was credited …
    assert b.submit(_order(CALL, OrderSide.SELL, 1.0)).status == OrderStatus.REJECTED  # … but no
    assert b.positions()[0].qty == -1.0


def test_long_option_locks_no_margin() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    b.submit(_order(CALL, OrderSide.BUY, 1.0))
    assert b.margin_used() == 0.0


def test_base_broker_margin_used_defaults_to_zero_for_cash_venues() -> None:
    assert PaperBroker().margin_used() == 0.0


def test_buy_rejected_without_cash_for_the_premium() -> None:
    b = _broker(cash=1_000.0)
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0))  # premium $5.4k > $1k cash
    assert o.status == OrderStatus.REJECTED
    assert b.positions() == []
    assert b.account().cash == 1_000.0


def test_lot_size_floor_is_not_relaxed_for_small_capital() -> None:
    """Deribit's 0.1-contract minimum/increment is structural (CLAUDE.md "Capital scale")."""
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    assert b.submit(_order(CALL, OrderSide.BUY, 0.05)).status == OrderStatus.REJECTED
    assert b.submit(_order(CALL, OrderSide.BUY, 0.15)).status == OrderStatus.REJECTED
    assert b.submit(_order(CALL, OrderSide.BUY, 0.2)).status == OrderStatus.FILLED


# --------------------------------------------------------------- expiry / assignment
def test_short_call_is_assigned_at_expiry_and_does_not_persist() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    b.submit(_order(CALL, OrderSide.SELL, 1.0))
    cash_after_sale = b.account().cash

    b.set_underlying("BTC", 120_000.0)  # settles $20k in the money
    settled = b.set_time(AFTER_EXPIRY)

    assert len(settled) == 1
    assert settled[0].intrinsic == pytest.approx(20_000.0)
    assert settled[0].contracts == -1.0
    assert b.positions() == []  # assigned, not silently carried
    assert b.margin_used() == 0.0  # collateral released
    delivery_fee = 1.5 / 10_000.0 * 120_000.0
    assert b.account().cash == pytest.approx(cash_after_sale - 20_000.0 - delivery_fee)


def test_long_put_out_of_the_money_expires_worthless_with_no_delivery_fee() -> None:
    b = _broker()
    b.set_quote(PUT, bid=0.04, ask=0.06, underlying=90_000.0)
    b.submit(_order(PUT, OrderSide.BUY, 1.0))
    cash_after_buy = b.account().cash
    b.set_underlying("BTC", 150_000.0)  # put is far OTM
    settled = b.set_time(AFTER_EXPIRY)
    assert settled[0].intrinsic == 0.0
    assert settled[0].fee == 0.0
    assert b.positions() == []
    assert b.account().cash == pytest.approx(cash_after_buy)


def test_order_on_an_expired_contract_is_rejected() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    b.set_time(AFTER_EXPIRY)
    assert b.submit(_order(CALL, OrderSide.SELL, 1.0)).status == OrderStatus.REJECTED


def test_resting_order_on_an_expired_contract_is_expired_at_settlement() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.SELL, 1.0, OrderType.LIMIT, limit_price=0.10))
    assert o.id is not None
    b.acknowledge(o.id)
    assert o.status == OrderStatus.OPEN
    b.set_time(AFTER_EXPIRY)
    assert o.status == OrderStatus.EXPIRED  # contract's clock ran out, not ours (qs-2c17)


# --------------------------------------------------------------- liquidation
def test_maintenance_breach_liquidates_the_short_through_the_ask() -> None:
    """The gap-through: a short-gamma book does not get the screen price in the move
    that liquidates it."""
    b = _broker(cash=20_000.0, gap_through_pct=0.5)
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    b.submit(_order(CALL, OrderSide.SELL, 1.0))
    assert not b.liquidations

    b.set_quote(CALL, bid=0.30, ask=0.34, underlying=120_000.0)  # vol + spot explode

    assert len(b.liquidations) == 1
    liq = b.liquidations[0]
    assert liq.fill_price == pytest.approx(0.34 * 120_000.0 * 1.5)
    assert liq.fill_price > liq.quoted_price  # filled through the offer, not at it
    assert b.positions() == []
    assert b.account().equity < 0  # a blown account shows up as blown


def test_no_liquidation_while_equity_covers_maintenance() -> None:
    b = _broker(cash=1_000_000.0)
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    b.submit(_order(CALL, OrderSide.SELL, 1.0))
    b.set_quote(CALL, bid=0.30, ask=0.34, underlying=120_000.0)
    assert b.liquidations == []
    assert b.positions()[0].qty == -1.0


# --------------------------------------------------------------- order lifecycle
def test_limit_enters_in_flight_then_ack_opens_then_fills_on_a_real_cross() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.03))
    assert o.status == OrderStatus.SUBMITTED
    assert o.id is not None
    assert b.acknowledge(o.id).status == OrderStatus.OPEN
    assert b.open_orders() == [o]

    b.set_quote(CALL, bid=0.028, ask=0.035, underlying=90_000.0)  # mid touched, ask did not
    assert o.status == OrderStatus.OPEN
    b.set_quote(CALL, bid=0.025, ask=0.03, underlying=90_000.0)  # a real offer at the limit
    assert o.status == OrderStatus.FILLED
    assert o.avg_fill_price == pytest.approx(0.03 * 90_000.0)


def test_limit_price_snaps_to_tick_and_sub_tick_is_rejected() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.0303))
    assert o.limit_price == pytest.approx(0.0305)  # 0.0005 BTC tick
    tiny = b.submit(_order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.0001))
    assert tiny.status == OrderStatus.REJECTED


def test_post_only_rejected_when_it_would_take_the_offer() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    crossing = _order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.06, post_only=True)
    assert b.submit(crossing).status == OrderStatus.REJECTED
    passive = _order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.04, post_only=True)
    assert b.submit(passive).status == OrderStatus.SUBMITTED


def test_cancel_in_flight_raises_barrier_and_cancel_after_ack_works() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.03))
    assert o.id is not None
    with pytest.raises(InFlightBarrierError, match="cancel"):
        b.cancel(o.id)
    b.acknowledge(o.id)
    b.modify(o.id, qty=0.5, limit_price=0.02)
    assert b.get_order(o.id).qty == 0.5  # type: ignore[union-attr]
    b.cancel(o.id)
    assert b.get_order(o.id).status == OrderStatus.CANCELED  # type: ignore[union-attr]


def test_submit_retry_is_idempotent() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.03))
    assert b.submit(o) is o
    assert len(b._orders) == 1


def test_resting_limit_expires_unfilled() -> None:
    b = _broker(limit_expire_marks=2)
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    o = b.submit(_order(CALL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=0.02))
    assert o.id is not None
    b.acknowledge(o.id)
    b.set_quote(CALL, bid=0.039, ask=0.059, underlying=90_000.0)
    assert o.status == OrderStatus.OPEN
    b.set_quote(CALL, bid=0.038, ask=0.058, underlying=90_000.0)
    assert o.status == OrderStatus.EXPIRED  # timed out, not canceled (qs-2c17)


def test_account_equity_is_cash_plus_signed_option_value() -> None:
    b = _broker()
    b.set_quote(CALL, bid=0.04, ask=0.06, underlying=90_000.0)
    b.submit(_order(CALL, OrderSide.SELL, 1.0))
    acct = b.account()
    assert acct.currency == "USD"
    # A written contract is a liability: equity = cash - mark value.
    assert acct.equity == pytest.approx(acct.cash - 0.05 * 90_000.0)
