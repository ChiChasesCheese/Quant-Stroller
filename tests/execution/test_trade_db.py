"""TradeDB — sqlite persistence for orders/fills (freqtrade persistence analog).

Not a second OMS: records what already passed LiveEngine → BrokerRouter.
"""

from __future__ import annotations

from pathlib import Path

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")


def _filled(order_id: str = "ord-1") -> Order:
    return Order(
        id=order_id,
        client_id="live-us.stock.AAPL",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=OrderStatus.FILLED,
        filled_qty=10.0,
        avg_fill_price=100.0,
    )


def test_record_order_and_fill_roundtrip(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    order = _filled()
    db.record(order)

    orders = db.orders()
    fills = db.fills()
    assert len(orders) == 1
    assert orders[0].id == "ord-1"
    assert orders[0].status == OrderStatus.FILLED
    assert len(fills) == 1
    assert fills[0].order_id == "ord-1"
    assert fills[0].qty == 10.0
    assert fills[0].price == 100.0
    assert fills[0].symbol == str(AAPL)


def test_record_is_idempotent_on_order_id(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    order = _filled()
    db.record(order)
    db.record(order)  # replay
    assert len(db.orders()) == 1
    assert len(db.fills()) == 1


def test_skips_unfilled_without_broker_id(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    pending = Order(
        client_id="x",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=1.0,
        status=OrderStatus.PENDING,
    )
    db.record(pending)
    assert db.orders() == []
    assert db.fills() == []
