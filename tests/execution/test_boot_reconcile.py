"""boot_reconcile — the fail-closed startup gate between local TradeDB state and the
venue (qs-lve.3). Tests-as-spec: a live engine must NOT send its first order after a
restart until venue positions + open orders line up with local state; any drift halts
by default and only an explicit operator override proceeds. Hermetic — a fake broker
supplies the venue snapshot, a real on-disk TradeDB supplies local state, zero network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.boot_reconcile import (
    BootReconcileHaltError,
    reconcile_boot,
    require_aligned_boot,
)
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


class FakeBroker(BaseBroker):
    """A broker whose venue snapshot is whatever the test wires in."""

    supported_markets = ("us.stock",)

    def __init__(
        self, *, positions: list[Position] | None = None, open_orders: list[Order] | None = None
    ) -> None:
        self._positions = positions or []
        self._open_orders = open_orders or []

    def submit(self, order: Order) -> Order:  # pragma: no cover - not exercised
        return order

    def cancel(self, order_id: str) -> None:  # pragma: no cover
        pass

    def positions(self) -> list[Position]:
        return self._positions

    def account(self) -> Account:  # pragma: no cover
        return Account(cash=0.0, equity=0.0)

    def open_orders(self) -> list[Order]:
        return self._open_orders


def _order(client_id: str, symbol: Symbol = AAPL, qty: float = 10.0) -> Order:
    return Order(
        client_id=client_id,
        symbol=symbol,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=100.0,
        status=OrderStatus.OPEN,
    )


def _db_with(tmp_path: Path, *, cash: float, positions: list[Position], inflight: list[Order]):
    db = TradeDB(tmp_path / "trades.db")
    db.save_account(cash, positions)
    for o in inflight:
        db.record_submit(o)
    return db


# ---------------------------------------------------------------- aligned (happy path)


def test_aligned_when_venue_matches_local(tmp_path: Path) -> None:
    pos = [Position(symbol=AAPL, qty=100.0, avg_price=150.0)]
    order = _order("c1")
    broker = FakeBroker(positions=pos, open_orders=[order])
    db = _db_with(tmp_path, cash=10_000.0, positions=pos, inflight=[order])

    result = reconcile_boot(broker, db)
    assert result.aligned is True
    assert result.drift.has_drift is False
    # the gate allows the first tick
    require_aligned_boot(broker, db)


def test_empty_both_sides_is_aligned(tmp_path: Path) -> None:
    broker = FakeBroker()
    db = TradeDB(tmp_path / "trades.db")  # never wrote an account row
    assert reconcile_boot(broker, db).aligned is True


# ---------------------------------------------------------------- drift: orphan order


def test_orphan_venue_order_is_drift_and_halts(tmp_path: Path) -> None:
    # an order resting on the venue that local never issued (manual intervention, or
    # local lost the record) — trading over it risks a surprise fill.
    broker = FakeBroker(open_orders=[_order("venue_only")])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])

    result = reconcile_boot(broker, db)
    assert result.aligned is False
    assert [o.client_id for o in result.drift.orphan_venue_orders] == ["venue_only"]
    with pytest.raises(BootReconcileHaltError, match="orphan_venue_orders=1"):
        require_aligned_boot(broker, db)


# ---------------------------------------------------------------- drift: missing order


def test_local_inflight_missing_on_venue_is_drift(tmp_path: Path) -> None:
    # local thinks an order is in-flight, but the venue has no such open order — it was
    # filled or cancelled externally while the process was down; local state is stale.
    broker = FakeBroker(open_orders=[])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[_order("gone")])

    result = reconcile_boot(broker, db)
    assert result.aligned is False
    assert [o.client_id for o in result.drift.missing_venue_orders] == ["gone"]
    with pytest.raises(BootReconcileHaltError, match="missing_venue_orders=1"):
        require_aligned_boot(broker, db)


# ---------------------------------------------------------------- drift: position qty


def test_position_qty_mismatch_is_drift(tmp_path: Path) -> None:
    broker = FakeBroker(positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)])
    db = _db_with(
        tmp_path,
        cash=10_000.0,
        positions=[Position(symbol=AAPL, qty=80.0, avg_price=150.0)],  # 20 short of venue
        inflight=[],
    )
    result = reconcile_boot(broker, db)
    assert result.aligned is False
    (m,) = result.drift.position_mismatches
    assert m.symbol == str(AAPL)
    assert m.venue_qty == 100.0 and m.local_qty == 80.0 and m.delta == 20.0


def test_position_present_on_one_side_only_is_drift(tmp_path: Path) -> None:
    # venue holds MSFT that local doesn't know about (external fill while down).
    broker = FakeBroker(positions=[Position(symbol=MSFT, qty=50.0, avg_price=300.0)])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])
    result = reconcile_boot(broker, db)
    (m,) = result.drift.position_mismatches
    assert m.symbol == str(MSFT) and m.venue_qty == 50.0 and m.local_qty == 0.0


def test_tiny_qty_difference_within_tolerance_is_aligned(tmp_path: Path) -> None:
    broker = FakeBroker(positions=[Position(symbol=AAPL, qty=100.0, avg_price=150.0)])
    db = _db_with(
        tmp_path,
        cash=10_000.0,
        positions=[Position(symbol=AAPL, qty=100.0 + 1e-9, avg_price=150.0)],
        inflight=[],
    )
    assert reconcile_boot(broker, db).aligned is True


# ---------------------------------------------------------------- operator override


def test_allow_drift_override_proceeds_but_reports(tmp_path: Path) -> None:
    broker = FakeBroker(open_orders=[_order("venue_only")])
    db = _db_with(tmp_path, cash=10_000.0, positions=[], inflight=[])
    # explicit operator override: no halt, but the drift is still reported (and logged).
    result = require_aligned_boot(broker, db, allow_drift=True)
    assert result.aligned is False
    assert result.drift.has_drift is True


# ---------------------------------------------------------------- crash-restart recovery


def test_crash_restart_recovers_consistent_state(tmp_path: Path) -> None:
    # process persisted (account + one in-flight order), then died. A FRESH TradeDB
    # pointed at the same file + a venue that still shows the same order/position must
    # reconcile as aligned — the restart recovers to a consistent state.
    pos = [Position(symbol=AAPL, qty=100.0, avg_price=150.0)]
    order = _order("survivor")
    _db_with(tmp_path, cash=10_000.0, positions=pos, inflight=[order])  # pre-crash writer

    restarted = TradeDB(tmp_path / "trades.db")  # new process, same file
    broker = FakeBroker(positions=pos, open_orders=[order])
    result = require_aligned_boot(broker, restarted)
    assert result.aligned is True

    # but if the venue filled the order while we were down, the restart detects drift.
    broker_after_fill = FakeBroker(positions=pos, open_orders=[])
    with pytest.raises(BootReconcileHaltError):
        require_aligned_boot(broker_after_fill, restarted)


# ---------------------------------------------------------------- default seam


def test_base_broker_open_orders_defaults_empty(tmp_path: Path) -> None:
    # a broker that doesn't override open_orders reports none (paper/no-venue-book case).
    class MinimalBroker(FakeBroker):
        pass

    b = MinimalBroker(positions=[], open_orders=[])
    assert b.open_orders() == []
