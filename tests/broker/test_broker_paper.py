import pytest

from quant.broker.order_state import InFlightBarrierError
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter


def _order(
    symbol: Symbol,
    side: OrderSide,
    qty: float,
    otype: OrderType = OrderType.MARKET,
) -> Order:
    return Order(client_id="t", symbol=symbol, side=side, type=otype, qty=qty)


def test_paper_buy_sell_roundtrip() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    buy = b.submit(_order(s, OrderSide.BUY, 10))
    assert buy.status == OrderStatus.FILLED
    assert b.account().cash < 10_000
    assert len(b.positions()) == 1

    b.set_mark(s, 110.0)
    sell = b.submit(_order(s, OrderSide.SELL, 10))
    assert sell.status == OrderStatus.FILLED
    assert b.positions() == []
    assert b.account().cash > 10_000  # profit from 100→110


def test_paper_broker_seeds_positions_and_marks_from_constructor() -> None:
    """qs-1kr: a resumed session restores yesterday's holdings via positions=,
    and account()/equity is sane immediately (marks seeded from market_price),
    before any fresh set_mark call."""
    s = Symbol.parse("us.stock.AAPL")
    seeded = [Position(symbol=s, qty=100.0, avg_price=150.0, market_price=155.0)]
    b = PaperBroker(initial_cash=87_500.0, positions=seeded)

    assert b.positions() == seeded
    acct = b.account()
    assert acct.cash == 87_500.0
    assert acct.equity == pytest.approx(87_500.0 + 100.0 * 155.0)

    # A further fill composes correctly on top of the restored position.
    b.set_mark(s, 160.0)
    sell = b.submit(_order(s, OrderSide.SELL, 40))
    assert sell.status == OrderStatus.FILLED
    remaining = b.positions()[0]
    assert remaining.qty == 60.0
    assert remaining.avg_price == 150.0  # shrinking keeps the restored avg_price


def test_paper_reject_no_mark() -> None:
    b = PaperBroker()
    o = b.submit(_order(Symbol.parse("us.stock.AAPL"), OrderSide.BUY, 1))
    assert o.status == OrderStatus.REJECTED


def test_paper_limit_without_price_is_rejected() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    # _order helper omits limit_price → reject (not a silent in-flight)
    o = b.submit(_order(s, OrderSide.BUY, 1, otype=OrderType.LIMIT))
    assert o.status == OrderStatus.REJECTED
    assert b.positions() == []
    assert b.account().cash == 10_000


def _limit(symbol: Symbol, side: OrderSide, qty: float, limit_price: float) -> Order:
    return Order(
        client_id="t",
        symbol=symbol,
        side=side,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=limit_price,
    )


def test_paper_reject_buy_when_insufficient_cash() -> None:
    b = PaperBroker(initial_cash=100.0, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_order(s, OrderSide.BUY, 2))  # notional 200 > cash 100
    assert o.status == OrderStatus.REJECTED
    assert b.positions() == []
    assert b.account().cash == 100.0


def test_paper_add_and_shrink_position_avg() -> None:
    b = PaperBroker(initial_cash=50_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    assert b.submit(_order(s, OrderSide.BUY, 10)).status == OrderStatus.FILLED
    b.set_mark(s, 120.0)
    assert b.submit(_order(s, OrderSide.BUY, 10)).status == OrderStatus.FILLED
    pos = b.positions()[0]
    assert pos.qty == 20.0
    assert pos.avg_price == 110.0  # (100*10 + 120*10) / 20

    assert b.submit(_order(s, OrderSide.SELL, 5)).status == OrderStatus.FILLED
    shrunk = b.positions()[0]
    assert shrunk.qty == 15.0
    assert shrunk.avg_price == 110.0  # shrinking keeps avg


def test_paper_market_buy_and_sell_helpers() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    buy = b.market_buy(s, qty=5, client_id="mb")
    assert buy.status == OrderStatus.FILLED
    assert buy.side == OrderSide.BUY
    assert buy.type == OrderType.MARKET
    assert len(b.positions()) == 1

    sell = b.market_sell(s, qty=5, client_id="ms")
    assert sell.status == OrderStatus.FILLED
    assert sell.side == OrderSide.SELL
    assert b.positions() == []


def test_router_dispatches_by_market() -> None:
    us_b = PaperBroker()
    us_b.supported_markets = ("us.stock",)  # type: ignore[misc]
    crypto_b = PaperBroker()
    crypto_b.supported_markets = ("crypto.spot",)  # type: ignore[misc]
    us_b.set_mark(Symbol.parse("us.stock.AAPL"), 100)
    crypto_b.set_mark(Symbol.parse("crypto.spot.BTC/USDT"), 50_000)

    r = BrokerRouter([us_b, crypto_b])
    assert r.for_symbol(Symbol.parse("us.stock.AAPL")) is us_b
    assert r.for_symbol(Symbol.parse("crypto.spot.BTC/USDT")) is crypto_b


def test_risk_blocks_oversize() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    rm = RiskManager(max_position_pct=0.10)
    check = rm.check(_order(s, OrderSide.BUY, 20), b.account(), mark_price=100.0)
    assert not check.ok  # 20 * 100 = 2000 > 10% of 10_000


def test_paper_limit_enters_in_flight_then_ack_opens() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    assert o.id is not None
    assert o.status == OrderStatus.SUBMITTED
    assert b.positions() == []
    assert b.account().cash == 10_000

    acked = b.acknowledge(o.id)
    assert acked.status == OrderStatus.OPEN


def test_paper_cancel_in_flight_raises_barrier_not_venue() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    assert o.status == OrderStatus.SUBMITTED
    assert o.id is not None
    with pytest.raises(InFlightBarrierError, match="cancel"):
        b.cancel(o.id)
    assert b.get_order(o.id) is not None
    assert b.get_order(o.id).status == OrderStatus.SUBMITTED  # type: ignore[union-attr]


def test_paper_modify_in_flight_raises_barrier() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    assert o.id is not None
    with pytest.raises(InFlightBarrierError, match="modify"):
        b.modify(o.id, qty=2.0)


def test_paper_cancel_and_modify_after_ack() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    assert o.id is not None
    b.acknowledge(o.id)
    modified = b.modify(o.id, qty=3.0, limit_price=98.0)
    assert modified.status == OrderStatus.OPEN
    assert modified.qty == 3.0
    assert modified.limit_price == 98.0
    b.cancel(o.id)
    assert b.get_order(o.id).status == OrderStatus.CANCELED  # type: ignore[union-attr]


def test_router_cancel_and_modify_dispatch() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    r = BrokerRouter([b])
    o = r.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    assert o.id is not None
    with pytest.raises(InFlightBarrierError):
        r.cancel(o.id)
    r.acknowledge(o.id)
    r.modify(o.id, qty=2.0)
    r.cancel(o.id)
    assert b.get_order(o.id).status == OrderStatus.CANCELED  # type: ignore[union-attr]


def test_paper_acked_limit_rests_then_fills_on_touch() -> None:
    """Restores qs-m7l coverage under the ack flow: no fill until mark touches limit."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=95.0))
    assert o.id is not None
    b.acknowledge(o.id)
    assert o.status == OrderStatus.OPEN
    assert b.positions() == []
    assert b.account().cash == 10_000  # no cash move until fill
    b.set_mark(s, 96.0)  # not yet
    assert o.status == OrderStatus.OPEN
    b.set_mark(s, 95.0)  # touch
    assert o.status == OrderStatus.FILLED
    assert o.filled_qty == 10.0
    assert o.avg_fill_price == 95.0
    assert b.account().cash == 10_000 - 95.0 * 10


def test_paper_acked_limit_sell_fills_when_mark_reaches() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    assert b.submit(_order(s, OrderSide.BUY, 5)).status == OrderStatus.FILLED
    sell = b.submit(_limit(s, OrderSide.SELL, 5, limit_price=110.0))
    assert sell.id is not None
    b.acknowledge(sell.id)
    b.set_mark(s, 105.0)
    assert sell.status == OrderStatus.OPEN
    b.set_mark(s, 110.0)
    assert sell.status == OrderStatus.FILLED
    assert b.positions() == []


def test_paper_marketable_limit_fills_at_ack_not_submit() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=105.0))  # marketable
    assert o.status == OrderStatus.SUBMITTED  # in-flight: not filled on submit
    assert b.positions() == []
    assert o.id is not None
    b.acknowledge(o.id)
    assert o.status == OrderStatus.FILLED
    assert o.avg_fill_price == 105.0  # fills at limit (conservative), not mark


def test_paper_acked_limit_expires_unfilled() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0, limit_expire_marks=2)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=90.0))
    assert o.id is not None
    b.acknowledge(o.id)
    b.set_mark(s, 99.0)  # age 1
    assert o.status == OrderStatus.OPEN
    b.set_mark(s, 98.0)  # age 2 → expire
    assert o.status == OrderStatus.EXPIRED  # timed out, not canceled (qs-2c17)
    assert b.positions() == []


def test_paper_chase_on_expire_fills_market_and_keeps_submit_arrival() -> None:
    b = PaperBroker(
        initial_cash=10_000, slippage_bps=0.0, limit_expire_marks=1, chase_on_expire=True
    )
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=90.0))
    assert o.arrival_price == 100.0  # TCA arrival stamped at submit (qs-lop)
    assert o.id is not None
    b.acknowledge(o.id)
    b.set_mark(s, 99.0)  # age 1 → chase: fill at market
    assert o.status == OrderStatus.FILLED
    assert o.avg_fill_price == 99.0
    assert o.arrival_price == 100.0  # chase keeps submit-time arrival


def test_paper_submit_retry_is_idempotent() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    again = b.submit(o)  # retry of a registered order must not mint a duplicate
    assert again is o
    assert again.status == OrderStatus.SUBMITTED
    assert len(b._orders) == 1

    m = b.submit(_order(s, OrderSide.BUY, 1))
    assert m.status == OrderStatus.FILLED
    cash_after = b.account().cash
    assert b.submit(m) is m  # retry of a filled market order: no double fill
    assert b.account().cash == cash_after


def _post_only(symbol: Symbol, side: OrderSide, qty: float, limit_price: float) -> Order:
    return Order(
        client_id="t",
        symbol=symbol,
        side=side,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=limit_price,
        post_only=True,
    )


def test_post_only_buy_rejected_when_limit_crosses_market() -> None:
    """qs-yjt6: a post-only BUY strictly through the current mark would take
    liquidity at submission — real venues reject it outright rather than
    resting/filling it."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("crypto.perp.BTC/USDT:USDT")
    b.set_mark(s, 100.0)
    o = b.submit(_post_only(s, OrderSide.BUY, 1, limit_price=105.0))  # strictly through (> mark)
    assert o.status == OrderStatus.REJECTED
    assert b.positions() == []
    assert b.account().cash == 10_000


def test_post_only_sell_rejected_when_limit_crosses_market() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("crypto.perp.BTC/USDT:USDT")
    b.set_mark(s, 100.0)
    o = b.submit(_post_only(s, OrderSide.SELL, 1, limit_price=95.0))  # strictly through (< mark)
    assert o.status == OrderStatus.REJECTED


def test_post_only_at_the_touch_rests_instead_of_rejecting() -> None:
    """A post-only order priced exactly AT the current mark is joining the touch
    (legitimate passive rest — PaperBroker has no bid/ask to distinguish "the
    touch" from "through the touch"), not a cross: it must be accepted and enter
    the normal in-flight -> ack -> OPEN lifecycle, not be rejected."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("crypto.perp.BTC/USDT:USDT")
    b.set_mark(s, 100.0)
    o = b.submit(_post_only(s, OrderSide.BUY, 1, limit_price=100.0))
    assert o.status == OrderStatus.SUBMITTED


def test_post_only_non_crossing_order_rests_normally() -> None:
    """A post-only order priced away from the market is unaffected: normal
    SUBMITTED → ack → OPEN resting-limit lifecycle."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("crypto.perp.BTC/USDT:USDT")
    b.set_mark(s, 100.0)
    o = b.submit(_post_only(s, OrderSide.BUY, 1, limit_price=95.0))  # away from market
    assert o.status == OrderStatus.SUBMITTED
    assert o.id is not None
    acked = b.acknowledge(o.id)
    assert acked.status == OrderStatus.OPEN
    b.set_mark(s, 95.0)
    assert acked.status == OrderStatus.FILLED  # ordinary touch-fill once it rests


def test_queue_ahead_blocks_fill_until_consumed_volume_clears_it() -> None:
    """qs-yjt6 queue-position approximation: with queue_ahead_multiple=1.0 a fresh
    resting order is assumed to have ``qty`` worth of same-price volume ahead of
    it. Touching the price does not fill it until enough volume has traded
    through that level (passed via ``set_mark(..., volume=...)``)."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0, queue_ahead_multiple=1.0)
    s = Symbol.parse("crypto.perp.BTC/USDT:USDT")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=95.0))
    assert o.id is not None
    b.acknowledge(o.id)
    assert o.status == OrderStatus.OPEN

    b.set_mark(s, 95.0, volume=4.0)  # touches, but only 4 of 10 queue-ahead consumed
    assert o.status == OrderStatus.OPEN
    assert o.filled_qty == 0.0

    b.set_mark(s, 95.0, volume=5.0)  # 9/10 consumed — still queued
    assert o.status == OrderStatus.OPEN

    b.set_mark(s, 95.0, volume=1.0)  # queue fully drained — now at the front
    assert o.status == OrderStatus.FILLED
    assert o.avg_fill_price == 95.0


def test_queue_ahead_multiple_zero_is_legacy_immediate_touch_fill() -> None:
    """Default queue_ahead_multiple=0.0 must not change any pre-existing
    PaperBroker behavior (backward compatible: no queue call sites pass volume)."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=95.0))
    assert o.id is not None
    b.acknowledge(o.id)
    b.set_mark(s, 95.0)  # no volume arg at all — touch fills immediately, as before
    assert o.status == OrderStatus.FILLED


def test_queue_ahead_without_volume_data_never_drains_but_can_still_expire_chase() -> None:
    """Honest pessimism: if the caller enables the queue model but never supplies
    volume, we do not assume progress — the order stays queued (never optimistic-
    fills) until it expires and (optionally) chases as a taker."""
    b = PaperBroker(
        initial_cash=10_000,
        slippage_bps=0.0,
        queue_ahead_multiple=1.0,
        limit_expire_marks=2,
        chase_on_expire=True,
    )
    s = Symbol.parse("crypto.perp.BTC/USDT:USDT")
    b.set_mark(s, 101.0)  # away from the limit so it rests instead of ack-filling
    o = b.submit(_limit(s, OrderSide.BUY, 10, limit_price=100.0))
    assert o.id is not None
    b.acknowledge(o.id)
    assert o.status == OrderStatus.OPEN
    b.set_mark(s, 100.0)  # touching every tick, but volume defaults to 0.0 -> no progress
    assert o.status == OrderStatus.OPEN
    b.set_mark(s, 100.0)  # age hits limit_expire_marks -> chase to market
    assert o.status == OrderStatus.FILLED
    assert o.avg_fill_price == 100.0  # chased at mark (slippage_bps=0.0)


def test_paper_double_acknowledge_is_idempotent() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=99.0))
    assert o.id is not None
    b.acknowledge(o.id)
    assert b.acknowledge(o.id).status == OrderStatus.OPEN  # re-ack: no raise, no reset
    marketable = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=101.0))
    assert marketable.id is not None
    b.acknowledge(marketable.id)
    assert b.acknowledge(marketable.id).status == OrderStatus.FILLED  # ack overtaken by fill


def test_paper_open_orders_reports_every_non_terminal_order() -> None:
    """qs-e1nu.8: "open order" means the same thing on both sides of a boot reconcile.

    This used to return the venue-acked (``OPEN``) set only, reasoning from the in-flight
    cancel barrier. But ``BaseBroker.open_orders``'s own contract is "resting / in-flight
    orders — the set startup boot-reconcile diffs against the local TradeDB", CCXT's
    ``fetch_open_orders`` is non-terminal, and ``TradeDB.open_orders`` is non-terminal —
    so a still-``SUBMITTED`` order was journaled locally, hidden here, and reported as
    "local has an order the venue lost": a false HALT for an order sitting in this very
    broker's dict. Cancellability is a different question, answered by the barrier itself
    (see the kill-sweep test below), not by narrowing what the venue admits to holding.
    """
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    in_flight = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=90.0))
    resting = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=91.0))
    assert in_flight.id is not None and resting.id is not None
    b.acknowledge(resting.id)  # only this one becomes OPEN; in_flight stays SUBMITTED

    assert {o.id for o in b.open_orders()} == {in_flight.id, resting.id}
    assert b.get_order(in_flight.id).status is OrderStatus.SUBMITTED
    assert b.get_order(resting.id).status is OrderStatus.OPEN


def test_a_filled_or_cancelled_order_drops_out_of_open_orders() -> None:
    """The other half of the definition: terminal is terminal. Without this, "non-terminal"
    could quietly become "everything ever submitted" and every restart would HALT."""
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    cancelled = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=91.0))
    assert cancelled.id is not None
    b.acknowledge(cancelled.id)
    b.cancel(cancelled.id)
    b.market_buy(s, 1, "filled-1")

    assert b.open_orders() == []


def test_the_kill_sweep_now_reports_an_in_flight_order_instead_of_not_seeing_it() -> None:
    """The one caller the old narrowing was reasoned from (qs-nl2f's ``cancel_all``).

    An unacked order cannot be cancelled — that is the in-flight barrier and it still
    holds. What changes is that the kill sweep now SEES it and says so, instead of
    silently sweeping a venue while an order it could not see was live. A kill that
    reports "1 order I could not cancel" is strictly better than one that reports success.
    """
    from quant.execution.router import BrokerRouter

    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    in_flight = b.submit(_limit(s, OrderSide.BUY, 1, limit_price=90.0))
    assert in_flight.id is not None

    (result,) = BrokerRouter([b]).cancel_all()

    assert result.attempted == 1
    assert result.succeeded == []
    assert [oid for oid, _ in result.failed] == [in_flight.id]
    assert "in-flight" in result.failed[0][1]
    assert result.ok is False


def test_paper_open_orders_empty_on_a_fresh_broker() -> None:
    # A new-process PaperBroker (e.g. quant kill's default paper mode) starts with no
    # persisted state to discover -- documented behavior, not a bug.
    assert PaperBroker(initial_cash=10_000).open_orders() == []
