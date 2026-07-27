"""broker_exec_client -- wrap any :class:`~quant.broker.base.BaseBroker` as a Nautilus
``LiveExecutionClient`` (qs-lve.18).

**Why this exists.** ADR-0008 put the live path on NautilusTrader, which ships native adapters
for okx / binance / bybit / interactive_brokers / polymarket -- but **not Alpaca and not
Deribit**. Deribit is not an edge case: it is the venue the crypto sell-vol pod (qs-y1na) has
to trade on. Without a bridge our brokers and Nautilus are two execution paths that never meet,
so either the v0.6 Nautilus work is wasted or the two paths silently diverge -- the exact
hazard :func:`quant.strategy.event_window.verify_parity` exists to catch.

**The load-bearing half is reconciliation, not order forwarding.** Forwarding is a few lines.
What decides whether a live book is safe is the three questions Nautilus asks a client at boot
and on demand -- what rests at the venue, what is this one order doing, what positions exist --
which land on ``open_orders`` / ``acknowledge`` / ``positions``. Those answers must come from
the venue, never from local memory: a client that reconciles against its own cache always
agrees with itself and is worth nothing. (A real Alpaca probe found ``open_orders`` returning
an inherited empty default while an order rested at the venue -- that is the failure this layer
would otherwise inherit wholesale.)

**Honest boundaries**, stated rather than papered over:

- :class:`BaseBroker` has **no trade-history seam**, so :meth:`generate_fill_reports` returns
  empty and Nautilus reconciles from order status instead (``filled_qty`` + ``avg_px``). That
  is lossy for multi-fill orders -- per-fill prices and commissions are simply not available
  through this interface. Fabricating a synthetic single fill would look like data.
- Translating a Nautilus ``InstrumentId`` back to our :class:`Symbol` needs a market taxonomy
  the ``InstrumentId`` does not carry. Where a broker serves more than one market we refuse to
  guess (see :meth:`_symbol_for`) rather than misfile the instrument.

Nautilus is imported lazily throughout, keeping the ``[nautilus]`` extra genuinely optional as
the rest of ``src/quant`` does.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType

if TYPE_CHECKING:  # pragma: no cover - typing only
    from nautilus_trader.model.identifiers import InstrumentId


def to_nautilus_order_status(status: OrderStatus) -> Any:
    """Our order status -> Nautilus's.

    Deliberately **total and explicit**: every member of :class:`OrderStatus` is listed, and an
    unlisted one raises. A ``dict.get(status, DEFAULT)`` would let a newly added status
    reconcile as whatever the default happened to be -- wrong, and silent, in a live book."""
    from nautilus_trader.model.enums import OrderStatus as N

    table = {
        OrderStatus.PENDING: N.INITIALIZED,
        OrderStatus.SUBMITTED: N.SUBMITTED,
        OrderStatus.OPEN: N.ACCEPTED,
        OrderStatus.PARTIAL: N.PARTIALLY_FILLED,
        OrderStatus.FILLED: N.FILLED,
        OrderStatus.CANCELED: N.CANCELED,
        OrderStatus.REJECTED: N.REJECTED,
    }
    try:
        return table[status]
    except KeyError:  # pragma: no cover - guarded by a totality test
        raise NotImplementedError(
            f"OrderStatus.{status.name} has no Nautilus counterpart; extend the table rather "
            f"than defaulting -- a silent default mis-reconciles live orders"
        ) from None


def instrument_id_for(symbol: Symbol, venue: str) -> InstrumentId:
    """Our :class:`Symbol` -> a Nautilus ``InstrumentId``.

    The code is carried through **verbatim**. For Deribit the code IS the contract
    (``BTC-28MAR25-100000-C`` = underlying, expiry, strike, right), so normalising it here
    would silently trade a different instrument."""
    from nautilus_trader.model.identifiers import InstrumentId, Venue
    from nautilus_trader.model.identifiers import Symbol as NautilusSymbol

    return InstrumentId(NautilusSymbol(symbol.code), Venue(venue))


def symbol_from_instrument_id(instrument_id: InstrumentId, *, market: str, kind: str) -> Symbol:
    """Inverse of :func:`instrument_id_for`.

    ``market`` / ``kind`` must be supplied: an ``InstrumentId`` carries venue and code but not
    our market taxonomy, and inferring it from the code shape is exactly the kind of guess that
    misfiles an instrument. The caller knows which broker it asked."""
    return Symbol(market=market, kind=kind, code=str(instrument_id.symbol))


def position_side_for(qty: float) -> Any:
    """Signed qty -> Nautilus ``PositionSide``.

    Nautilus carries side and magnitude separately; we carry a signed quantity. Collapsing that
    wrong makes a short book reconcile as flat or long -- a silent mis-read of real exposure."""
    from nautilus_trader.model.enums import PositionSide

    if qty > 0:
        return PositionSide.LONG
    if qty < 0:
        return PositionSide.SHORT
    return PositionSide.FLAT


def _derived_account_id(client_id: str) -> Any:
    """Default ``AccountId`` for a client, with the sharp edge made visible.

    Nautilus splits an ``AccountId`` on ``-`` to recover its issuer and then asserts the issuer
    equals the client id -- so a client id that itself contains ``-`` (``QUANT-BRIDGE``)
    produces the issuer ``QUANT`` and fails deep inside Cython with a message about
    ``id.value`` that says nothing about the real cause. Refusing here, in the caller's terms,
    costs one comparison and saves that hunt."""
    from nautilus_trader.model.identifiers import AccountId

    if "-" in client_id:
        raise ValueError(
            f"client_id {client_id!r} contains '-', which Nautilus uses to split AccountId into "
            f"issuer and number, so the derived account would be issued by "
            f"{client_id.split('-')[0]!r} and be rejected. Use a client_id without '-', or pass "
            f"account_id= explicitly."
        )
    return AccountId(f"{client_id}-001")


@lru_cache(maxsize=1)
def _client_class() -> type:
    """Define the Nautilus subclass on first use.

    A class statement needs its base at definition time, which would force a module-level
    ``nautilus_trader`` import and break the repo's rule that the ``[nautilus]`` extra stays
    optional. Building the class on demand keeps that rule; ``lru_cache`` makes it one class,
    so ``isinstance`` stays meaningful across calls."""
    from nautilus_trader.core.uuid import UUID4
    from nautilus_trader.execution.reports import OrderStatusReport, PositionStatusReport
    from nautilus_trader.live.execution_client import LiveExecutionClient
    from nautilus_trader.model.enums import (
        OrderSide as NautilusSide,
    )
    from nautilus_trader.model.enums import (
        OrderType as NautilusType,
    )
    from nautilus_trader.model.enums import TimeInForce
    from nautilus_trader.model.identifiers import ClientOrderId, VenueOrderId
    from nautilus_trader.model.objects import Quantity

    class _BrokerExecutionClient(LiveExecutionClient):
        """A Nautilus execution client whose venue is a :class:`BaseBroker`."""

        def __init__(
            self,
            *,
            broker: BaseBroker,
            symbol_resolver: Any = None,
            account_id: Any = None,
            **kwargs: Any,
        ) -> None:
            super().__init__(**kwargs)
            self._broker = broker
            self._symbol_resolver = symbol_resolver
            self._set_account_id(account_id or _derived_account_id(str(self.id)))

        # ------------------------------------------------------------------ helpers

        def _symbol_for(self, instrument_id: Any) -> Symbol:
            """Nautilus instrument -> our :class:`Symbol`.

            Refuses to guess when the broker serves several markets. Alpaca serves both
            ``us.stock`` and ``crypto.spot``; picking one by the shape of the code ('/' means
            crypto) is a heuristic that quietly routes an order to the wrong market. An
            explicit ``symbol_resolver`` is the caller's way of saying which."""
            if self._symbol_resolver is not None:
                resolved = self._symbol_resolver(instrument_id)
                return resolved  # type: ignore[no-any-return]
            markets = self._broker.supported_markets
            if len(markets) != 1:
                raise ValueError(
                    f"{type(self._broker).__name__} serves {len(markets)} markets {markets}; an "
                    f"InstrumentId carries no market taxonomy, so pass symbol_resolver= rather "
                    f"than having the bridge guess which market {instrument_id} belongs to"
                )
            market, kind = markets[0].split(".", 1)
            return symbol_from_instrument_id(instrument_id, market=market, kind=kind)

        def _order_status_report(self, order: Order) -> Any:
            ts = self._clock.timestamp_ns()
            return OrderStatusReport(
                account_id=self.account_id,
                instrument_id=instrument_id_for(order.symbol, str(self.venue)),
                venue_order_id=VenueOrderId(str(order.id)),
                client_order_id=ClientOrderId(order.client_id) if order.client_id else None,
                order_side=(NautilusSide.BUY if order.side == OrderSide.BUY else NautilusSide.SELL),
                order_type=(
                    NautilusType.LIMIT if order.type == OrderType.LIMIT else NautilusType.MARKET
                ),
                time_in_force=TimeInForce.GTC,
                order_status=to_nautilus_order_status(order.status),
                quantity=Quantity.from_str(f"{order.qty:.8f}"),
                filled_qty=Quantity.from_str(f"{order.filled_qty:.8f}"),
                report_id=UUID4(),
                ts_accepted=ts,
                ts_last=ts,
                ts_init=ts,
            )

        # ------------------------------------------------------- reconciliation (reads)

        async def generate_order_status_reports(self, command: Any) -> list[Any]:
            """What rests at the venue -- the set Nautilus diffs against its cache at boot.

            Straight from :meth:`BaseBroker.open_orders`. Answering from ``self._cache`` would
            make the reconciler agree with itself by construction."""
            return [self._order_status_report(o) for o in self._broker.open_orders()]

        async def generate_order_status_report(self, command: Any) -> Any | None:
            """One specific order's current venue state, via :meth:`BaseBroker.acknowledge`.

            ``None`` means the venue does not know this order -- distinct from an error, and
            what Nautilus expects for an unrecognised id."""
            venue_order_id = getattr(command, "venue_order_id", None)
            if venue_order_id is None:
                return None
            try:
                order = self._broker.acknowledge(str(venue_order_id))
            except (KeyError, LookupError):
                return None
            return self._order_status_report(order)

        async def generate_position_status_reports(self, command: Any) -> list[Any]:
            ts = self._clock.timestamp_ns()
            out = []
            for p in self._broker.positions():
                out.append(
                    PositionStatusReport(
                        account_id=self.account_id,
                        instrument_id=instrument_id_for(p.symbol, str(self.venue)),
                        position_side=position_side_for(p.qty),
                        quantity=Quantity.from_str(f"{abs(p.qty):.8f}"),
                        report_id=UUID4(),
                        ts_last=ts,
                        ts_init=ts,
                    )
                )
            return out

        async def generate_fill_reports(self, command: Any) -> list[Any]:
            """Empty by construction -- :class:`BaseBroker` exposes no trade-history seam.

            Nautilus falls back to reconciling from order status (``filled_qty`` + ``avg_px``),
            which is lossy for multi-fill orders: per-fill prices and commissions are not
            obtainable through this interface. Synthesising one fill from the average would
            look like data we do not have, so we return nothing and say why."""
            return []

        # ------------------------------------------------------------- commands (writes)

        async def _submit_order(self, command: Any) -> None:
            nautilus_order = command.order
            self.generate_order_submitted(
                strategy_id=command.strategy_id,
                instrument_id=nautilus_order.instrument_id,
                client_order_id=nautilus_order.client_order_id,
                ts_event=self._clock.timestamp_ns(),
            )
            try:
                symbol = self._symbol_for(nautilus_order.instrument_id)
            except ValueError as exc:
                # DENIED, not REJECTED: the venue never saw this. Nautilus keeps the two apart
                # because they mean different things to an operator -- a config gap on our side
                # vs a refusal on theirs. Letting the exception escape would instead take down
                # the client and every other order it manages.
                self.generate_order_denied(
                    strategy_id=command.strategy_id,
                    instrument_id=nautilus_order.instrument_id,
                    client_order_id=nautilus_order.client_order_id,
                    reason=str(exc),
                    ts_event=self._clock.timestamp_ns(),
                )
                return
            our = Order(
                client_id=str(nautilus_order.client_order_id),
                symbol=symbol,
                side=(OrderSide.BUY if nautilus_order.side == NautilusSide.BUY else OrderSide.SELL),
                type=(
                    OrderType.LIMIT
                    if nautilus_order.order_type == NautilusType.LIMIT
                    else OrderType.MARKET
                ),
                qty=float(nautilus_order.quantity),
                limit_price=(
                    float(nautilus_order.price)
                    if getattr(nautilus_order, "price", None) is not None
                    else None
                ),
            )
            try:
                placed = self._broker.submit(our)
            except Exception as exc:  # venue refusal is a normal outcome, not a crash
                self.generate_order_rejected(
                    strategy_id=command.strategy_id,
                    instrument_id=nautilus_order.instrument_id,
                    client_order_id=nautilus_order.client_order_id,
                    reason=str(exc),
                    ts_event=self._clock.timestamp_ns(),
                )
                return
            if placed.status == OrderStatus.REJECTED:
                self.generate_order_rejected(
                    strategy_id=command.strategy_id,
                    instrument_id=nautilus_order.instrument_id,
                    client_order_id=nautilus_order.client_order_id,
                    reason="venue rejected",
                    ts_event=self._clock.timestamp_ns(),
                )
                return
            self.generate_order_accepted(
                strategy_id=command.strategy_id,
                instrument_id=nautilus_order.instrument_id,
                client_order_id=nautilus_order.client_order_id,
                venue_order_id=VenueOrderId(str(placed.id)),
                ts_event=self._clock.timestamp_ns(),
            )

        async def _cancel_order(self, command: Any) -> None:
            venue_order_id = command.venue_order_id
            if venue_order_id is None:
                self.generate_order_cancel_rejected(
                    strategy_id=command.strategy_id,
                    instrument_id=command.instrument_id,
                    client_order_id=command.client_order_id,
                    venue_order_id=None,
                    reason="no venue_order_id; BaseBroker.cancel keys on the venue id",
                    ts_event=self._clock.timestamp_ns(),
                )
                return
            self._broker.cancel(str(venue_order_id))
            self.generate_order_canceled(
                strategy_id=command.strategy_id,
                instrument_id=command.instrument_id,
                client_order_id=command.client_order_id,
                venue_order_id=venue_order_id,
                ts_event=self._clock.timestamp_ns(),
            )

        async def _connect(self) -> None:
            """Prove the venue answers before declaring the client connected.

            ``account()`` is the cheapest round trip that fails loudly on bad credentials --
            connecting optimistically would defer that failure to the first order."""
            self._broker.account()

        async def _disconnect(self) -> None:
            return None

    return _BrokerExecutionClient


def BrokerExecutionClient(*, broker: BaseBroker, **kwargs: Any) -> Any:  # noqa: N802
    """Build a Nautilus execution client backed by ``broker``.

    A factory rather than a class statement so ``nautilus_trader`` stays a lazy import (see
    :func:`_client_class`); the returned object is a genuine ``LiveExecutionClient`` subclass
    instance, and the class is stable across calls."""
    return _client_class()(broker=broker, **kwargs)
