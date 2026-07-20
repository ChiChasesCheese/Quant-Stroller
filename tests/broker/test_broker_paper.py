from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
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


def test_paper_reject_no_mark() -> None:
    b = PaperBroker()
    o = b.submit(_order(Symbol.parse("us.stock.AAPL"), OrderSide.BUY, 1))
    assert o.status == OrderStatus.REJECTED


def test_paper_reject_limit_without_price() -> None:
    b = PaperBroker(initial_cash=10_000)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(_order(s, OrderSide.BUY, 1, otype=OrderType.LIMIT))
    assert o.status == OrderStatus.REJECTED
    assert b.positions() == []
    assert b.account().cash == 10_000


def test_paper_limit_rests_without_silent_fill() -> None:
    """LIMIT must not fill on submit — queue / non-fill is the honest path (qs-m7l)."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = Order(
        client_id="t",
        symbol=s,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=10,
        limit_price=95.0,  # passive — mark is above
    )
    out = b.submit(o)
    assert out.status == OrderStatus.SUBMITTED
    assert out.id is not None
    assert out.filled_qty == 0.0
    assert b.positions() == []
    assert b.account().cash == 10_000  # no cash move until fill


def test_paper_limit_buy_fills_when_mark_touches() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(
        Order(
            client_id="t",
            symbol=s,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            qty=10,
            limit_price=95.0,
        )
    )
    assert o.status == OrderStatus.SUBMITTED
    b.set_mark(s, 95.0)  # touch
    filled = b._orders[o.id]
    assert filled.status == OrderStatus.FILLED
    assert filled.filled_qty == 10.0
    assert filled.avg_fill_price == 95.0
    assert len(b.positions()) == 1
    assert b.account().cash == 10_000 - 95.0 * 10


def test_paper_limit_sell_fills_when_mark_reaches() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    assert b.submit(_order(s, OrderSide.BUY, 5)).status == OrderStatus.FILLED
    sell = b.submit(
        Order(
            client_id="t",
            symbol=s,
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            qty=5,
            limit_price=110.0,
        )
    )
    assert sell.status == OrderStatus.SUBMITTED
    b.set_mark(s, 105.0)  # not yet
    assert b._orders[sell.id].status == OrderStatus.SUBMITTED
    b.set_mark(s, 110.0)
    assert b._orders[sell.id].status == OrderStatus.FILLED
    assert b.positions() == []


def test_paper_limit_expires_unfilled() -> None:
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0, limit_expire_marks=2)
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(
        Order(
            client_id="t",
            symbol=s,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            qty=10,
            limit_price=90.0,
        )
    )
    b.set_mark(s, 99.0)  # age 1
    assert b._orders[o.id].status == OrderStatus.SUBMITTED
    b.set_mark(s, 98.0)  # age 2 → expire
    assert b._orders[o.id].status == OrderStatus.CANCELED
    assert b.positions() == []
    assert b.account().cash == 10_000


def test_paper_limit_chase_on_expire_takes_market() -> None:
    b = PaperBroker(
        initial_cash=10_000, slippage_bps=0.0, limit_expire_marks=1, chase_on_expire=True
    )
    s = Symbol.parse("us.stock.AAPL")
    b.set_mark(s, 100.0)
    o = b.submit(
        Order(
            client_id="t",
            symbol=s,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            qty=10,
            limit_price=90.0,
        )
    )
    b.set_mark(s, 101.0)  # expire + chase at mark
    filled = b._orders[o.id]
    assert filled.status == OrderStatus.FILLED
    assert filled.avg_fill_price == 101.0
    assert len(b.positions()) == 1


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
