"""TradeDB — sqlite persistence for orders/fills (freqtrade persistence analog).

Not a second OMS: records what already passed LiveEngine → BrokerRouter.
"""

from __future__ import annotations

from pathlib import Path

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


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


def test_account_snapshot_roundtrip(tmp_path: Path) -> None:
    """qs-1kr: save_account/load_account carry cash + positions across a fresh
    TradeDB instance — the persistence a scheduled daily_flow(book=) call needs
    since each Prefect invocation otherwise starts a brand-new in-memory broker."""
    db = TradeDB(tmp_path / "trades.db")
    positions = [
        Position(symbol=AAPL, qty=100.0, avg_price=150.0, market_price=155.0),
        Position(symbol=MSFT, qty=-50.0, avg_price=300.0, market_price=None),
    ]
    db.save_account(87_500.0, positions)

    # A fresh TradeDB instance pointed at the same file sees the same snapshot
    # (this is exactly what a NEW Prefect flow-run process does each day).
    reloaded = TradeDB(tmp_path / "trades.db")
    got = reloaded.load_account()
    assert got is not None
    cash, pos = got
    assert cash == 87_500.0
    assert len(pos) == 2
    by_symbol = {str(p.symbol): p for p in pos}
    assert by_symbol[str(AAPL)].qty == 100.0
    assert by_symbol[str(AAPL)].avg_price == 150.0
    assert by_symbol[str(AAPL)].market_price == 155.0
    assert by_symbol[str(MSFT)].qty == -50.0
    assert by_symbol[str(MSFT)].market_price is None


def test_account_snapshot_never_saved_returns_none(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    assert db.load_account() is None


def test_account_snapshot_save_is_idempotent_overwrite(tmp_path: Path) -> None:
    """Each save fully replaces the prior snapshot (single row) — no accumulation,
    no need to replay every historical fill to reconstruct current state."""
    db = TradeDB(tmp_path / "trades.db")
    db.save_account(100_000.0, [Position(symbol=AAPL, qty=10.0, avg_price=100.0)])
    db.save_account(99_000.0, [Position(symbol=AAPL, qty=20.0, avg_price=105.0)])

    cash, pos = db.load_account()  # type: ignore[misc]
    assert cash == 99_000.0
    assert len(pos) == 1
    assert pos[0].qty == 20.0
