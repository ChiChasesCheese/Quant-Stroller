from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter


def _order(symbol: Symbol, side: OrderSide, qty: float) -> Order:
    return Order(client_id="t", symbol=symbol, side=side, type=OrderType.MARKET, qty=qty)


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
