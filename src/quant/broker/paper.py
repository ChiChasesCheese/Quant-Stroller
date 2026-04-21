"""Minimal in-memory paper broker. Fills market orders at a supplied mark price."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from quant.broker.base import BaseBroker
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

    def submit(self, order: Order) -> Order:
        mark = self._marks.get(str(order.symbol))
        if order.type != OrderType.MARKET:
            order.status = OrderStatus.REJECTED
            return order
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
        order.status = OrderStatus.FILLED
        order.filled_qty = order.qty
        order.avg_fill_price = fill
        order.created_at = datetime.now(tz=UTC)
        self._orders[order.id] = order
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

    def cancel(self, order_id: str) -> None:
        if (o := self._orders.get(order_id)) is not None and o.status == OrderStatus.PENDING:
            o.status = OrderStatus.CANCELED

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def account(self) -> Account:
        equity = self._cash + sum((p.market_value or 0.0) for p in self._positions.values())
        return Account(cash=self._cash, equity=equity, positions=self.positions())
