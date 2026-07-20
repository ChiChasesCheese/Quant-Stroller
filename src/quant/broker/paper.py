"""Minimal in-memory paper broker. Fills market orders at a supplied mark price.

Limit orders enter ``SUBMITTED`` (in-flight) until :meth:`acknowledge` moves them
to ``OPEN``. Cancel/modify while in-flight raise :class:`InFlightBarrierError`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from quant.broker.base import BaseBroker
from quant.broker.order_state import ensure_mutable, transition
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position


class PaperBroker(BaseBroker):
    name = "paper"
    supported_markets = ("us.stock", "crypto.spot", "crypto.perp", "cn.stock", "onchain.eth")

    def __init__(self, initial_cash: float = 100_000.0, slippage_bps: float = 2.0) -> None:
        self._cash = initial_cash
        self._positions: dict[str, Position] = {}
        self._orders: dict[str, Order] = {}
        self._marks: dict[str, float] = {}
        self.slippage = slippage_bps / 10_000

    def set_mark(self, symbol: Symbol, price: float) -> None:
        self._marks[str(symbol)] = price
        if (pos := self._positions.get(str(symbol))) is not None:
            self._positions[str(symbol)] = pos.model_copy(update={"market_price": price})

    def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    def submit(self, order: Order) -> Order:
        if order.type == OrderType.LIMIT:
            return self._submit_limit(order)
        return self._submit_market(order)

    def _submit_limit(self, order: Order) -> Order:
        if order.limit_price is None:
            order.status = OrderStatus.REJECTED
            return order
        mark = self._marks.get(str(order.symbol))
        if mark is None:
            order.status = OrderStatus.REJECTED
            return order
        order.id = uuid4().hex
        order.status = transition(OrderStatus.PENDING, OrderStatus.SUBMITTED)
        order.created_at = datetime.now(tz=UTC)
        self._orders[order.id] = order
        return order

    def _submit_market(self, order: Order) -> Order:
        mark = self._marks.get(str(order.symbol))
        if mark is None:
            order.status = OrderStatus.REJECTED
            return order
        slip = mark * self.slippage * (1 if order.side == OrderSide.BUY else -1)
        fill = mark + slip
        notional = fill * order.qty

        if order.side == OrderSide.BUY:
            if notional > self._cash:
                order.status = OrderStatus.REJECTED
                return order
            self._cash -= notional
            self._upsert_position(order.symbol, order.qty, fill)
        else:
            self._cash += notional
            self._upsert_position(order.symbol, -order.qty, fill)

        order.id = uuid4().hex
        # Sync paper fill collapses the in-flight window: PENDING → FILLED.
        order.status = transition(OrderStatus.PENDING, OrderStatus.FILLED)
        order.filled_qty = order.qty
        order.avg_fill_price = fill
        order.created_at = datetime.now(tz=UTC)
        self._orders[order.id] = order
        return order

    def acknowledge(self, order_id: str) -> Order:
        order = self._require(order_id)
        order.status = transition(order.status, OrderStatus.OPEN)
        return order

    def modify(
        self,
        order_id: str,
        *,
        qty: float | None = None,
        limit_price: float | None = None,
    ) -> Order:
        order = self._require(order_id)
        ensure_mutable(order.status, action="modify")
        if qty is not None:
            order.qty = qty
        if limit_price is not None:
            order.limit_price = limit_price
        return order

    def cancel(self, order_id: str) -> None:
        order = self._require(order_id)
        ensure_mutable(order.status, action="cancel")
        order.status = transition(order.status, OrderStatus.CANCELED)

    def _require(self, order_id: str) -> Order:
        order = self._orders.get(order_id)
        if order is None:
            raise LookupError(f"unknown order_id={order_id}")
        return order

    def _upsert_position(self, symbol: Symbol, qty_delta: float, fill_price: float) -> None:
        key = str(symbol)
        mark = self._marks.get(key, fill_price)
        existing = self._positions.get(key)
        if existing is None:
            if qty_delta == 0:
                return
            self._positions[key] = Position(
                symbol=symbol, qty=qty_delta, avg_price=fill_price, market_price=mark
            )
            return
        new_qty = existing.qty + qty_delta
        if abs(new_qty) < 1e-12:
            self._positions.pop(key, None)
            return
        if existing.qty * qty_delta < 0:
            avg = existing.avg_price  # shrinking
        else:
            avg = (existing.avg_price * existing.qty + fill_price * qty_delta) / new_qty
        self._positions[key] = Position(
            symbol=symbol, qty=new_qty, avg_price=avg, market_price=mark
        )

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def account(self) -> Account:
        equity = self._cash + sum((p.market_value or 0.0) for p in self._positions.values())
        return Account(cash=self._cash, equity=equity, positions=self.positions())
