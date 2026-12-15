"""BaseBroker — the extension point for supporting new markets/venues.

Adding a market = writing a new BaseBroker subclass.  Upper layers
(strategy, execution) only depend on this interface, never on an adapter.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position

#: The strictest client-order-id rule among the venues we send to: OKX ``clOrdId`` takes 1-32
#: ASCII letters and digits. Alpaca takes any id up to 128 characters, so an id that passes
#: here is accepted everywhere.
_VENUE_CLIENT_ID = re.compile(r"[A-Za-z0-9]{1,32}")


def venue_client_id(order: Order) -> str | None:
    """Our ``client_id`` as the venue's client order id, or ``None`` if it cannot be sent (qs-rnyt).

    Sending it is what makes a submit idempotent at the venue: after a timeout the order can
    be looked up by the id we chose, and a retry carrying the same id is refused as a
    duplicate instead of filled twice. Ids built by the live engine always qualify
    (:func:`quant.execution.engine.decision_client_id`). An id from another caller that does
    not fit the rule is withheld rather than sent to be rejected, so that order goes out
    without one, exactly as before.
    """
    cid = order.client_id
    return cid if _VENUE_CLIENT_ID.fullmatch(cid) else None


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

    def margin_used(self) -> float:
        """Collateral currently locked by margined positions, in the account currency.

        Zero for every cash/spot venue (buying a share or a coin locks nothing beyond
        the cash already spent), which is why the default is 0.0 rather than abstract.
        A margined venue — a written option on ``crypto.option``, a futures short —
        overrides it, because there the binding constraint on book size is *collateral*,
        not cash: ``account().equity - margin_used()`` is what is actually deployable.
        Kept on this ABC (rather than a parallel options broker interface) so upper
        layers ask one question of every venue (qs-cob3)."""
        return 0.0

    def open_orders(self) -> list[Order]:
        """Venue-side resting / in-flight orders — the set startup boot-reconcile
        (qs-lve.3) diffs against the local TradeDB before allowing the first tick.

        **Every non-terminal order the venue holds**, which is what makes the diff a
        comparison of like with like: ``TradeDB.open_orders`` is non-terminal on the local
        side, and ccxt's ``fetch_open_orders`` is non-terminal on the venue side. An
        adapter that narrows further manufactures drift — ``PaperBroker`` returned ``OPEN``
        only until qs-e1nu.8, so an unacked LIMIT order it was demonstrably holding read as
        "local has an order the venue lost", i.e. a false HALT every tick.

        Default is empty: a broker with no venue-side order book (or no way to query it)
        reports none. Real venue adapters (CCXT / Alpaca) override this to fetch live open
        orders; ``PaperBroker`` returns its own non-terminal orders (resting and in-flight
        alike). Cancellability is a SEPARATE question — an in-flight order appears here and
        still refuses ``cancel`` via the in-flight barrier."""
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
