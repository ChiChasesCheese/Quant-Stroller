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

    def for_symbol(self, symbol: Symbol) -> BaseBroker:
        for b in self._brokers:
            if b.supports(symbol):
                return b
        raise LookupError(f"No broker supports {symbol.market_full}")

    def submit(self, order: Order) -> Order:
        return self.for_symbol(order.symbol).submit(order)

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
