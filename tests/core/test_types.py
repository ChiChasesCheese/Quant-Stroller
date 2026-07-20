from datetime import UTC, datetime

from quant.core.symbols import Symbol
from quant.core.types import Bar, Order, OrderSide, OrderType, Position


def test_bar_construction() -> None:
    bar = Bar(
        symbol=Symbol.parse("us.stock.AAPL"),
        ts=datetime(2024, 1, 2, 21, 0, tzinfo=UTC),
        timeframe="1d",
        open=185.0,
        high=190.0,
        low=184.0,
        close=189.0,
        volume=1_000_000,
    )
    assert bar.close == 189.0
    assert bar.symbol.code == "AAPL"


def test_order_defaults() -> None:
    o = Order(
        client_id="c1",
        symbol=Symbol.parse("crypto.spot.BTC/USDT"),
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=0.01,
    )
    assert o.status == "pending"
    assert o.filled_qty == 0.0
    assert o.post_only is False


def test_position_pnl() -> None:
    p = Position(
        symbol=Symbol.parse("us.stock.AAPL"),
        qty=10,
        avg_price=180.0,
        market_price=190.0,
    )
    assert p.market_value == 1900.0
    assert p.unrealized_pnl == 100.0


def test_position_without_market_price_has_no_pnl() -> None:
    # No mark → mark-to-market fields stay None (do not silently treat as 0).
    p = Position(
        symbol=Symbol.parse("us.stock.AAPL"),
        qty=10,
        avg_price=180.0,
    )
    assert p.market_price is None
    assert p.market_value is None
    assert p.unrealized_pnl is None
