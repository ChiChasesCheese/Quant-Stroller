"""BaseBroker — the extension point for supporting new markets/venues.

Adding a market = writing a new BaseBroker subclass.  Upper layers
(strategy, execution) only depend on this interface, never on an adapter.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position


class BaseBroker(ABC):
    name: str = "base"
    supported_markets: tuple[str, ...] = ()

    def supports(self, symbol: Symbol) -> bool:
        return symbol.market_full in self.supported_markets

    @abstractmethod
    def submit(self, order: Order) -> Order:
        """Submit and (if accepted) populate order.id / status."""

    @abstractmethod
    def cancel(self, order_id: str) -> None: ...

    def modify(
        self,
        order_id: str,
        *,
        qty: float | None = None,
        limit_price: float | None = None,
    ) -> Order:
        """Amend a venue-acked order. In-flight orders must raise InFlightBarrierError."""
        raise NotImplementedError(f"{type(self).__name__} does not support modify")

    def acknowledge(self, order_id: str) -> Order:
        """Apply venue ack (SUBMITTED → OPEN). Paper/sim only; live adapters no-op via sync submit."""
        raise NotImplementedError(f"{type(self).__name__} does not support acknowledge")

    @abstractmethod
    def positions(self) -> list[Position]: ...

    @abstractmethod
    def account(self) -> Account: ...

    def open_orders(self) -> list[Order]:
        """Venue-side resting / in-flight orders — the set startup boot-reconcile
        (qs-lve.3) diffs against the local TradeDB before allowing the first tick.
        Default is empty: a broker with no venue-side order book (or no way to query
        it) reports none. Real venue adapters (CCXT / Alpaca) override this to fetch
        live open orders; PaperBroker exposes its resting limit orders."""
        return []

    def market_buy(self, symbol: Symbol, qty: float, client_id: str) -> Order:
        from quant.core.types import Order

        return self.submit(
            Order(
                client_id=client_id,
                symbol=symbol,
                side=OrderSide.BUY,
                type=OrderType.MARKET,
                qty=qty,
            )
        )

    def market_sell(self, symbol: Symbol, qty: float, client_id: str) -> Order:
        from quant.core.types import Order

        return self.submit(
            Order(
                client_id=client_id,
                symbol=symbol,
                side=OrderSide.SELL,
                type=OrderType.MARKET,
                qty=qty,
            )
        )
