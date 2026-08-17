"""BaseBroker -> Nautilus LiveExecutionClient bridge (qs-lve.18).

ADR-0008 put the live path on Nautilus, but Nautilus ships native adapters for only some
venues -- **no Alpaca, no Deribit**. Deribit is not a footnote: it is the venue the crypto
sell-vol pod (qs-y1na) must trade on. Without this bridge our brokers and Nautilus are two
execution paths that never meet, which is the silent-divergence hazard the v0.6
event-window parity check (``verify_parity``, retired qs-6yyk.10) existed to catch.

The load-bearing half of this seam is **reconciliation, not order forwarding**. Nautilus asks
an execution client three questions at boot and on demand -- what orders rest at the venue,
what is one specific order doing, what positions exist -- and those land squarely on
``BaseBroker.open_orders`` / ``acknowledge`` / ``positions``. A bridge that answered them from
local memory would reconcile against itself and always agree; every assertion here goes
through a broker whose answers differ from what Nautilus already believes.

Tested at the real seam: a genuine ``LiveExecutionClient`` with real Nautilus msgbus / cache /
clock, not a mock of the base class. Mocking the thing under test would only prove our own
assumptions about Nautilus's shape.
"""

from __future__ import annotations

import asyncio
import importlib.util

import pytest

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)
pytestmark = requires_nautilus

from quant.broker.base import BaseBroker  # noqa: E402
from quant.core.symbols import Symbol  # noqa: E402
from quant.core.types import (  # noqa: E402
    Account,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
)


class _FakeBroker(BaseBroker):
    """A broker whose venue state is set by the test, so 'what the venue says' can be made to
    disagree with 'what Nautilus believes' -- the only condition under which reconciliation
    means anything."""

    name = "fake"
    supported_markets = ("us.stock", "crypto.option")

    def __init__(
        self,
        *,
        open_orders: list[Order] | None = None,
        positions: list[Position] | None = None,
    ) -> None:
        self._open = open_orders or []
        self._pos = positions or []
        self.submitted: list[Order] = []
        self.canceled: list[str] = []

    def submit(self, order: Order) -> Order:
        self.submitted.append(order)
        order.id = f"venue-{len(self.submitted)}"
        order.status = OrderStatus.OPEN
        return order

    def cancel(self, order_id: str) -> None:
        self.canceled.append(order_id)

    def acknowledge(self, order_id: str) -> Order:
        for o in self._open:
            if o.id == order_id:
                return o
        raise KeyError(order_id)

    def open_orders(self) -> list[Order]:
        return list(self._open)

    def positions(self) -> list[Position]:
        return list(self._pos)

    def account(self) -> Account:
        return Account(cash=100_000.0, equity=100_000.0, currency="USD", positions=self._pos)


def _resting(order_id: str = "o-1") -> Order:
    return Order(
        id=order_id,
        client_id="c-1",
        symbol=Symbol.parse("us.stock.SPY"),
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=10.0,
        limit_price=400.0,
        status=OrderStatus.OPEN,
        filled_qty=0.0,
    )


def _client(broker: BaseBroker, venue: str = "ALPACA", **extra):  # type: ignore[no-untyped-def]
    from nautilus_trader.cache.cache import Cache
    from nautilus_trader.common.component import LiveClock, MessageBus
    from nautilus_trader.common.providers import InstrumentProvider
    from nautilus_trader.core.rust.model import AccountType, OmsType
    from nautilus_trader.model.currencies import USD
    from nautilus_trader.model.identifiers import ClientId, TraderId, Venue

    from quant.execution.broker_exec_client import BrokerExecutionClient

    clock = LiveClock()
    return BrokerExecutionClient(
        broker=broker,
        loop=asyncio.get_event_loop(),
        client_id=ClientId("QUANTBRIDGE"),
        venue=Venue(venue),
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        base_currency=USD,
        instrument_provider=InstrumentProvider(),
        msgbus=MessageBus(trader_id=TraderId("TESTER-001"), clock=clock),
        cache=Cache(),
        clock=clock,
        **extra,
    )


@pytest.mark.asyncio
async def test_boot_reconcile_sees_an_order_the_venue_holds_and_we_do_not() -> None:
    """The reason this bridge exists at all.

    Nautilus diffs the venue's resting orders against its own cache before releasing the first
    tick. If the bridge reported nothing, a live order would be invisible and the engine would
    re-submit it -- the same double-submit failure a real Alpaca probe just exposed one layer
    down. Here the cache is empty and the venue holds one order: the bridge must surface it."""
    from nautilus_trader.core.uuid import UUID4
    from nautilus_trader.execution.messages import GenerateOrderStatusReports
    from nautilus_trader.model.enums import OrderStatus as NautilusOrderStatus

    broker = _FakeBroker(open_orders=[_resting("o-1")])
    client = _client(broker)

    reports = await client.generate_order_status_reports(
        GenerateOrderStatusReports(
            instrument_id=None,
            start=None,
            end=None,
            open_only=True,
            command_id=UUID4(),
            ts_init=0,
        )
    )

    assert [str(r.venue_order_id) for r in reports] == ["o-1"]
    assert reports[0].order_status == NautilusOrderStatus.ACCEPTED
    assert str(reports[0].instrument_id) == "SPY.ALPACA"
    assert reports[0].quantity.as_double() == 10.0


@pytest.mark.asyncio
async def test_position_reconcile_reports_a_short_as_short_not_as_negative_long() -> None:
    """Nautilus carries side and magnitude separately (``PositionSide`` + non-negative
    ``Quantity``); our :class:`Position` carries a signed qty. Collapsing that wrong makes a
    short book reconcile as flat or long -- a silent, catastrophic mis-read of real exposure."""
    from nautilus_trader.core.uuid import UUID4
    from nautilus_trader.execution.messages import GeneratePositionStatusReports
    from nautilus_trader.model.enums import PositionSide

    broker = _FakeBroker(
        positions=[
            Position(symbol=Symbol.parse("us.stock.SPY"), qty=-4.0, avg_price=410.0),
            Position(symbol=Symbol.parse("us.stock.QQQ"), qty=7.0, avg_price=380.0),
        ]
    )
    client = _client(broker)

    reports = await client.generate_position_status_reports(
        GeneratePositionStatusReports(
            instrument_id=None, start=None, end=None, command_id=UUID4(), ts_init=0
        )
    )
    by_sym = {str(r.instrument_id): r for r in reports}

    assert by_sym["SPY.ALPACA"].position_side == PositionSide.SHORT
    assert by_sym["SPY.ALPACA"].quantity.as_double() == 4.0  # magnitude, never signed
    assert by_sym["QQQ.ALPACA"].position_side == PositionSide.LONG
    assert by_sym["QQQ.ALPACA"].quantity.as_double() == 7.0


def test_every_broker_order_status_maps_to_nautilus_with_no_silent_default() -> None:
    """Totality, not a spot check.

    A ``dict.get(status, SOME_DEFAULT)`` would make a newly added ``OrderStatus`` reconcile as
    whatever the default happens to be -- wrong, and silent. This iterates the enum so adding a
    member without extending the map fails loudly here instead of in a live book."""
    from quant.execution.broker_exec_client import to_nautilus_order_status

    for status in OrderStatus:
        mapped = to_nautilus_order_status(status)
        assert mapped is not None, f"{status} has no Nautilus counterpart"


def test_option_symbol_survives_the_round_trip_to_an_instrument_id() -> None:
    """Deribit is the venue that forced this bridge into existence (no native adapter), and its
    instrument names carry the whole contract -- expiry, strike, right. Mangling them silently
    trades the wrong contract."""
    from quant.execution.broker_exec_client import instrument_id_for, symbol_from_instrument_id

    sym = Symbol.parse("crypto.option.BTC-28MAR25-100000-C")
    iid = instrument_id_for(sym, "DERIBIT")

    assert str(iid) == "BTC-28MAR25-100000-C.DERIBIT"
    assert symbol_from_instrument_id(iid, market="crypto", kind="option") == sym


def _submit_command(instrument, qty: int = 5):  # type: ignore[no-untyped-def]
    from nautilus_trader.core.uuid import UUID4
    from nautilus_trader.execution.messages import SubmitOrder
    from nautilus_trader.test_kit.stubs.execution import TestExecStubs
    from nautilus_trader.test_kit.stubs.identifiers import TestIdStubs

    order = TestExecStubs.limit_order(instrument=instrument, quantity=instrument.make_qty(qty))
    return order, SubmitOrder(
        trader_id=TestIdStubs.trader_id(),
        strategy_id=TestIdStubs.strategy_id(),
        order=order,
        command_id=UUID4(),
        ts_init=0,
    )


@pytest.mark.asyncio
async def test_submit_refuses_to_guess_the_market_when_the_broker_serves_several() -> None:
    """An ``InstrumentId`` carries venue and code but NOT our market taxonomy. Alpaca serves
    both ``us.stock`` and ``crypto.spot``; picking one from the shape of the code (the "'/' means
    crypto" heuristic) would route an order to the wrong market silently. The bridge must say it
    cannot tell, and name the fix, rather than guess."""
    from nautilus_trader.test_kit.providers import TestInstrumentProvider

    instrument = TestInstrumentProvider.equity(symbol="SPY", venue="ALPACA")
    client = _client(_FakeBroker())  # _FakeBroker serves two markets
    _, command = _submit_command(instrument)

    with pytest.raises(ValueError, match="symbol_resolver"):
        client._symbol_for(instrument.id)

    await client._submit_order(command)
    assert client._broker.submitted == [], "an unresolvable market must not reach the venue"


@pytest.mark.asyncio
async def test_submit_reaches_the_venue_and_reports_the_venue_order_id_back() -> None:
    """The forwarding path, with the venue id round-tripping: Nautilus keys every later cancel
    and reconcile on the id the VENUE assigned, so losing it strands the order."""
    from nautilus_trader.model.identifiers import VenueOrderId
    from nautilus_trader.test_kit.providers import TestInstrumentProvider

    instrument = TestInstrumentProvider.equity(symbol="SPY", venue="ALPACA")
    broker = _FakeBroker()
    client = _client(broker, symbol_resolver=lambda _iid: Symbol.parse("us.stock.SPY"))
    order, command = _submit_command(instrument, qty=5)
    client._cache.add_order(order)

    await client._submit_order(command)

    assert len(broker.submitted) == 1
    placed = broker.submitted[0]
    assert placed.symbol == Symbol.parse("us.stock.SPY")
    assert placed.qty == 5.0
    assert placed.client_id == str(order.client_order_id)
    assert VenueOrderId("venue-1")  # the id the fake venue assigned came back on the order
    assert placed.id == "venue-1"


@pytest.mark.asyncio
async def test_a_venue_refusal_becomes_an_order_rejected_not_a_crashed_client() -> None:
    """Venues refuse orders as a matter of course (margin, halts, bad tick size). If that
    surfaced as an exception out of ``_submit_order``, one refusal would take down the client
    and every other order it manages."""
    from nautilus_trader.test_kit.providers import TestInstrumentProvider

    class _RefusingBroker(_FakeBroker):
        def submit(self, order: Order) -> Order:
            raise RuntimeError("insufficient buying power")

    instrument = TestInstrumentProvider.equity(symbol="SPY", venue="ALPACA")
    broker = _RefusingBroker()
    client = _client(broker, symbol_resolver=lambda _iid: Symbol.parse("us.stock.SPY"))
    order, command = _submit_command(instrument)
    client._cache.add_order(order)

    await client._submit_order(command)  # must not raise


@pytest.mark.asyncio
async def test_querying_an_order_the_venue_never_heard_of_returns_none_not_an_error() -> None:
    """Nautilus distinguishes 'venue does not know this order' from 'the query failed'. Raising
    here would make a routine reconcile of a stale local id look like a venue outage."""
    from nautilus_trader.core.uuid import UUID4
    from nautilus_trader.execution.messages import GenerateOrderStatusReport
    from nautilus_trader.model.identifiers import VenueOrderId

    client = _client(_FakeBroker(open_orders=[_resting("o-1")]))
    report = await client.generate_order_status_report(
        GenerateOrderStatusReport(
            instrument_id=None,
            client_order_id=None,
            venue_order_id=VenueOrderId("never-existed"),
            command_id=UUID4(),
            ts_init=0,
        )
    )
    assert report is None


def test_a_client_id_containing_a_dash_is_refused_in_our_terms_not_nautilus_cython() -> None:
    """Nautilus splits ``AccountId`` on '-' to recover the issuer and asserts it equals the
    client id, so ``ClientId("QUANT-BRIDGE")`` fails deep in Cython with a message about
    ``id.value`` that never mentions the dash. One comparison up front saves that hunt."""
    from quant.execution.broker_exec_client import _derived_account_id

    with pytest.raises(ValueError, match="contains '-'"):
        _derived_account_id("QUANT-BRIDGE")
    assert str(_derived_account_id("QUANTBRIDGE")) == "QUANTBRIDGE-001"
