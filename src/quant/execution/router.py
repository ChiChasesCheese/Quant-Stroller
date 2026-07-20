"""Route orders to the appropriate broker based on symbol.market_full."""

from __future__ import annotations

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, Position


class BrokerRouter:
    def __init__(self, brokers: list[BaseBroker]) -> None:
        if not brokers:
            raise ValueError("At least one broker required")
        self._brokers = brokers
        self._order_broker: dict[str, BaseBroker] = {}

    def for_symbol(self, symbol: Symbol) -> BaseBroker:
        for b in self._brokers:
            if b.supports(symbol):
                return b
        raise LookupError(f"No broker supports {symbol.market_full}")

    def submit(self, order: Order) -> Order:
        broker = self.for_symbol(order.symbol)
        result = broker.submit(order)
        if result.id is not None:
            self._order_broker[result.id] = broker
        return result

    def cancel(self, order_id: str) -> None:
        self._broker_for(order_id).cancel(order_id)

    def modify(
        self,
        order_id: str,
        *,
        qty: float | None = None,
        limit_price: float | None = None,
    ) -> Order:
        return self._broker_for(order_id).modify(order_id, qty=qty, limit_price=limit_price)

    def acknowledge(self, order_id: str) -> Order:
        return self._broker_for(order_id).acknowledge(order_id)

    def _broker_for(self, order_id: str) -> BaseBroker:
        broker = self._order_broker.get(order_id)
        if broker is None:
            raise LookupError(f"unknown order_id={order_id}")
        return broker

    def positions(self) -> list[Position]:
        out: list[Position] = []
        for b in self._brokers:
            out.extend(b.positions())
        return out

    def account(self) -> Account:
        eq = 0.0
        cash = 0.0
        positions: list[Position] = []
        ccy = "USD"
        for b in self._brokers:
            a = b.account()
            eq += a.equity
            cash += a.cash
            positions.extend(a.positions)
            ccy = a.currency
        return Account(cash=cash, equity=eq, currency=ccy, positions=positions)
