"""The contract every ``BaseBroker`` owes its callers, asserted once for all four adapters.

Four ABCs are the repo's extension points, but only ``Strategy`` had a *shared* contract test
(``tests/strategy/test_strategy_contract.py`` + ``test_contract_is_universal.py``).
``BaseBroker`` had four hand-written per-adapter files instead — which means each adapter was
measured against whatever its author happened to remember, and the seams upper layers actually
depend on (``open_orders`` for boot-reconcile, terminal-status monotonicity for the OMS,
``supports`` for routing) were pinned in some adapters and not others. That is how
``AlpacaBroker.open_orders`` shipped inheriting the empty default and left a live order
invisible (qs-lve.3 probe, 2026-07-27): nothing enumerated the adapters and asked all of them
the same question.

This file asks the same question of all of them. Every case is hermetic — the two venue
adapters run against a **stateful fake venue** that records what was submitted and replays it
on the open-orders read path, so ``submit → open_orders`` really round-trips instead of being
two independently-stubbed constants. No network, no keys.

The registry is the load-bearing part: :func:`test_the_registry_covers_every_concrete_broker`
compares ``CASES`` against every concrete ``BaseBroker`` subclass reachable from ``quant.``,
so a fifth adapter that arrives without a case here fails CI rather than shipping unchecked.
"""

from __future__ import annotations

import importlib
import inspect
import math
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

import quant.broker
from quant.broker.base import BaseBroker
from quant.broker.order_state import TERMINAL, advance
from quant.broker.paper import PaperBroker
from quant.broker.paper_options import PaperOptionsBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position

# Reuse the recorded-payload construction the per-adapter tests already own (patch targets for
# ``ccxt.binance`` / ``TradingClient`` + the ccxt unified-market stub) rather than writing a
# second, drifting copy of the same venue plumbing.
from tests.broker.test_broker_adapters import _alpaca_broker, _ccxt_broker

#: A venue-acked order that is still working. Deliberately NOT ``SUBMITTED``: that is the
#: in-flight state (message sent, ack not applied) which :mod:`quant.broker.order_state` puts
#: behind a barrier, and which ``open_orders`` excludes by design.
RESTING: frozenset[OrderStatus] = frozenset({OrderStatus.OPEN, OrderStatus.PARTIAL})

#: Markets used to probe ``supports``: each case's "foreign" symbols are this pool minus the
#: adapter's own ``supported_markets``, so no case has to hand-pick a counter-example.
_MARKET_POOL: tuple[str, ...] = (
    "us.stock",
    "crypto.spot",
    "crypto.perp",
    "crypto.option",
    "cn.stock",
    "onchain.eth",
)

AAPL = Symbol.parse("us.stock.AAPL")
BTC = Symbol.parse("crypto.spot.BTC/USDT")
CALL = Symbol.parse("crypto.option.BTC-28MAR25-100000-C")
BEFORE_EXPIRY = datetime(2025, 3, 1, tzinfo=UTC)


class VenueRejectedError(RuntimeError):
    """What a real venue raises for an order id it has never seen.

    ``ccxt`` raises ``OrderNotFound``; alpaca-py raises ``APIError``. The fakes below raise
    this instead, which keeps the assertion about the ADAPTER rather than about the vendor
    SDK: an adapter that caught the venue's error would turn a failed cancel into a silent
    success, and :func:`test_cancel_of_an_unknown_order_fails_loudly` would go red.
    """


# --------------------------------------------------------------------- stateful fake venues
class _CcxtVenue:
    """The exchange's order book, in ccxt unified shape, with memory.

    ``fetch_open_orders`` replays what ``create_order`` recorded (minus anything terminal),
    which is what makes the ``submit → open_orders`` round trip a real assertion. Market
    orders come back ``closed`` (the venue collapsed submit/ack/fill into one response),
    limits come back ``open`` and rest — the two shapes the adapter must classify apart.

    Re-sending an order identical to one the venue already reported done replays the
    **stale pre-fill message** instead of opening a second order — the reconnect case
    :func:`~quant.broker.order_state.advance` exists for. An adapter that assigned the venue
    status straight onto the order would walk ``FILLED`` back to ``OPEN`` right there.
    """

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, object]] = {}
        self._by_key: dict[tuple[str, str, str, float], str] = {}
        self._n = 0

    def create_order(
        self,
        code: str,
        otype: str,
        side: str,
        amount: float,
        price: float | None,
        params: dict[str, object],
    ) -> dict[str, object]:
        del params
        key = (code, otype, side, float(amount))
        prior = self._by_key.get(key)
        if prior is not None and self.rows[prior]["status"] != "open":
            stale = dict(self.rows[prior])
            stale.update({"status": "open", "filled": 0.0, "average": None})
            return stale
        self._n += 1
        oid = f"ccxt-{self._n}"
        resting = otype == "limit"
        self.rows[oid] = {
            "id": oid,
            "clientOrderId": f"c-{self._n}",
            "symbol": code,
            "side": side,
            "type": otype,
            "amount": float(amount),
            "filled": 0.0 if resting else float(amount),
            "average": None if resting else 100.0,
            "price": price,
            "status": "open" if resting else "closed",
        }
        self._by_key[key] = oid
        return dict(self.rows[oid])

    def fetch_open_orders(self, *_a: object, **_kw: object) -> list[dict[str, object]]:
        return [dict(r) for r in self.rows.values() if r["status"] == "open"]

    def cancel_order(self, order_id: str, *_a: object, **_kw: object) -> None:
        row = self.rows.get(order_id)
        if row is None:
            raise VenueRejectedError(f"ccxt: order {order_id} not found")
        row["status"] = "canceled"


class _AlpacaVenue:
    """Same idea for alpaca-py: ``submit_order`` records, ``get_orders`` replays the open set.

    ``get_orders`` filters to the statuses alpaca's ``QueryOrderStatus.OPEN`` covers
    (new / accepted / partially_filled) — the venue-side filter the adapter must ASK for, and
    whose absence once left a resting order invisible to boot-reconcile. Re-sending an order
    the venue already reported done replays its stale ``new`` message, same as ``_CcxtVenue``.
    """

    _OPEN_STATUSES = ("new", "accepted", "partially_filled")

    def __init__(self) -> None:
        self.rows: dict[str, MagicMock] = {}
        self._by_key: dict[tuple[str, str, str, bool], str] = {}
        self._n = 0

    def submit_order(self, req: object) -> MagicMock:
        limit = getattr(req, "limit_price", None)
        resting = limit is not None
        qty = str(getattr(req, "qty", 0))
        side_value = str(getattr(getattr(req, "side", ""), "value", ""))
        symbol = str(getattr(req, "symbol", ""))
        key = (symbol, qty, side_value, resting)
        prior = self._by_key.get(key)
        if prior is not None and self.rows[prior].status not in self._OPEN_STATUSES:
            done = self.rows[prior]
            return MagicMock(
                id=done.id,
                client_order_id=done.client_order_id,
                symbol=done.symbol,
                side=done.side,
                qty=done.qty,
                status="new",
                filled_qty="0",
                filled_avg_price=None,
                limit_price=done.limit_price,
            )
        self._n += 1
        oid = f"alp-{self._n}"
        row = MagicMock(
            id=oid,
            client_order_id=f"c-{self._n}",
            symbol=symbol,
            side=MagicMock(value=side_value),
            qty=qty,
            status="accepted" if resting else "filled",
            filled_qty="0" if resting else qty,
            filled_avg_price=None if resting else "100.0",
            limit_price=str(limit) if resting else None,
        )
        self.rows[oid] = row
        self._by_key[key] = oid
        return row

    def get_orders(self, *_a: object, **_kw: object) -> list[MagicMock]:
        return [r for r in self.rows.values() if r.status in self._OPEN_STATUSES]

    def cancel_order_by_id(self, order_id: str, *_a: object, **_kw: object) -> None:
        row = self.rows.get(order_id)
        if row is None:
            raise VenueRejectedError(f"alpaca: order {order_id} not found")
        row.status = "canceled"


# ------------------------------------------------------------------------------- the registry
@dataclass(frozen=True)
class BrokerCase:
    """One adapter, plus the adapter-specific *how* each contract question needs.

    The tests below only ever say WHAT must hold; everything venue-shaped (which symbol,
    how a resting order is reached, how a position gets seeded) lives here, once per adapter.
    ``build`` returns a freshly-wired broker so no state leaks between parametrized runs.
    """

    name: str
    cls: type[BaseBroker]
    build: Callable[[], BaseBroker]
    #: submit through this adapter's real path until the order is venue-acked and working.
    rest: Callable[[BaseBroker], Order]
    #: submit through this adapter's real path until the venue reports a terminal status.
    settle: Callable[[BaseBroker], Order]
    #: what this venue raises for an id it has never seen (see :class:`VenueRejectedError`).
    cancel_error: type[BaseException]


def _order(
    symbol: Symbol,
    side: OrderSide,
    qty: float,
    otype: OrderType = OrderType.MARKET,
    limit_price: float | None = None,
) -> Order:
    return Order(
        client_id="contract",
        symbol=symbol,
        side=side,
        type=otype,
        qty=qty,
        limit_price=limit_price,
    )


# ---- PaperBroker ------------------------------------------------------------------------
def _paper() -> PaperBroker:
    broker = PaperBroker(initial_cash=100_000.0)
    broker.set_mark(AAPL, 100.0)
    broker.market_buy(AAPL, 10.0, "seed")  # seed one position for the positions/account probes
    return broker


def _paper_rest(broker: BaseBroker) -> Order:
    # Priced away from the mark so it rests instead of filling on the ack.
    order = broker.submit(_order(AAPL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=90.0))
    assert order.id is not None
    return broker.acknowledge(order.id)


def _paper_settle(broker: BaseBroker) -> Order:
    return broker.market_buy(AAPL, 1.0, "settle")


# ---- PaperOptionsBroker -----------------------------------------------------------------
def _paper_options() -> PaperOptionsBroker:
    broker = PaperOptionsBroker(initial_cash=200_000.0, now=BEFORE_EXPIRY)
    broker.set_quote(CALL, bid=0.05, ask=0.06, underlying=100_000.0)
    broker.submit(_order(CALL, OrderSide.BUY, 1.0))  # seed one position
    return broker


def _paper_options_rest(broker: BaseBroker) -> Order:
    # 0.01 coin is on the tick grid (0.0005) and far below the 0.06 offer, so it rests.
    order = broker.submit(_order(CALL, OrderSide.BUY, 0.1, OrderType.LIMIT, limit_price=0.01))
    assert order.id is not None
    return broker.acknowledge(order.id)


def _paper_options_settle(broker: BaseBroker) -> Order:
    return broker.submit(_order(CALL, OrderSide.BUY, 0.1))


# ---- CCXTBroker -------------------------------------------------------------------------
def _ccxt() -> BaseBroker:
    venue = _CcxtVenue()
    mock = MagicMock()
    mock.create_order.side_effect = venue.create_order
    mock.fetch_open_orders.side_effect = venue.fetch_open_orders
    mock.cancel_order.side_effect = venue.cancel_order
    mock.fetch_balance.return_value = {"total": {"BTC": 0.5, "USDT": 1_000.0}}
    mock.fetch_ticker.return_value = {"last": 100.0}
    return _ccxt_broker(mock)


def _ccxt_rest(broker: BaseBroker) -> Order:
    return broker.submit(_order(BTC, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=99.0))


def _ccxt_settle(broker: BaseBroker) -> Order:
    return broker.submit(_order(BTC, OrderSide.BUY, 1.0))


# ---- AlpacaBroker -----------------------------------------------------------------------
def _alpaca() -> BaseBroker:
    venue = _AlpacaVenue()
    client = MagicMock()
    client.submit_order.side_effect = venue.submit_order
    client.get_orders.side_effect = venue.get_orders
    client.cancel_order_by_id.side_effect = venue.cancel_order_by_id
    client.get_all_positions.return_value = [
        MagicMock(symbol="AAPL", qty="10", avg_entry_price="150", current_price="160")
    ]
    client.get_account.return_value = MagicMock(cash="5000", equity="6600", currency="USD")
    return _alpaca_broker(client)  # type: ignore[no-any-return]


def _alpaca_rest(broker: BaseBroker) -> Order:
    return broker.submit(_order(AAPL, OrderSide.BUY, 1.0, OrderType.LIMIT, limit_price=90.0))


def _alpaca_settle(broker: BaseBroker) -> Order:
    return broker.submit(_order(AAPL, OrderSide.BUY, 1.0))


def _cases() -> list[BrokerCase]:
    from quant.broker.alpaca import AlpacaBroker
    from quant.broker.ccxt_broker import CCXTBroker

    return [
        BrokerCase("paper", PaperBroker, _paper, _paper_rest, _paper_settle, LookupError),
        BrokerCase(
            "paper_options",
            PaperOptionsBroker,
            _paper_options,
            _paper_options_rest,
            _paper_options_settle,
            LookupError,
        ),
        BrokerCase("ccxt", CCXTBroker, _ccxt, _ccxt_rest, _ccxt_settle, VenueRejectedError),
        BrokerCase(
            "alpaca", AlpacaBroker, _alpaca, _alpaca_rest, _alpaca_settle, VenueRejectedError
        ),
    ]


CASES = _cases()
IDS = [c.name for c in CASES]


def _concrete_brokers() -> set[type[BaseBroker]]:
    """Every non-abstract ``BaseBroker`` subclass this repo ships.

    Subclasses only register once their module is imported, so import the whole
    ``quant.broker`` package plus ``execution.broker_factory`` (which imports every adapter it
    can build) before walking. Filtering on ``quant.`` — not ``quant.broker.`` — means an
    adapter parked outside the package is still caught, while the ``FakeBroker`` stand-ins
    that other test modules define are not.
    """
    importlib.import_module("quant.execution.broker_factory")
    for mod in pkgutil.iter_modules(quant.broker.__path__):
        importlib.import_module(f"{quant.broker.__name__}.{mod.name}")

    seen: set[type[BaseBroker]] = set()
    stack: list[type[BaseBroker]] = [BaseBroker]
    while stack:
        for sub in stack.pop().__subclasses__():
            if sub not in seen:
                seen.add(sub)
                stack.append(sub)
    return {c for c in seen if c.__module__.startswith("quant.") and not inspect.isabstract(c)}


def test_the_registry_covers_every_concrete_broker() -> None:
    """A contract tested against a hand-written list is not a contract, it is four examples.

    ``tests/strategy/test_contract_is_universal.py`` binds the strategy contract to a runtime
    registry for the same reason. ``BaseBroker`` has no runtime registry, so the type graph is
    the registry: adding a fifth adapter without adding a case here fails HERE rather than
    shipping an unchecked venue into the router.
    """
    assert _concrete_brokers() == {c.cls for c in CASES}
    assert len(IDS) == len(set(IDS)), "case ids must be unique or -k selection is ambiguous"


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_supports_agrees_with_supported_markets(case: BrokerCase) -> None:
    """``BrokerRouter.for_symbol`` routes on ``supports`` alone, so a market the adapter
    declares but does not claim (or claims but never declared) mis-routes an order to a venue
    that cannot fill it."""
    broker = case.build()
    assert broker.supported_markets, f"{case.name} claims no market — it can never be routed to"
    assert broker.name and broker.name != "base", f"{case.name} did not override BaseBroker.name"

    for market in broker.supported_markets:
        assert broker.supports(Symbol.parse(f"{market}.PROBE")), (
            f"{case.name} declares {market} but supports() refuses it"
        )

    foreign = [m for m in _MARKET_POOL if m not in broker.supported_markets]
    assert foreign, f"{case.name}: no counter-example market left in the pool"
    for market in foreign:
        assert not broker.supports(Symbol.parse(f"{market}.PROBE")), (
            f"{case.name} claims {market} without declaring it in supported_markets"
        )


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_submit_reports_a_status_the_lifecycle_can_reach(case: BrokerCase) -> None:
    """Two-sided classification, which everything downstream keys off.

    An order leaves ``submit`` in a status that (a) the lifecycle graph can reach from
    ``PENDING`` and (b) lands on the correct side of the terminal split: the resting path is
    working, the settled path is done. (b) is the discriminating half — get it wrong and
    ``open_orders`` and the OMS disagree about whether an order is still alive.

    Be honest about (a): today's graph makes *every* non-PENDING status reachable from
    PENDING, so the ``advance`` clause only really pins "submit moved the order somewhere"
    (an adapter that returned it still PENDING has silently not sent it). It is written
    against the graph rather than against ``!= PENDING`` so that tightening ``_ALLOWED``
    later — dropping the ``PENDING → FILLED`` shortcut, say — automatically starts catching
    adapters that jump.
    """
    resting = case.rest(case.build())
    settled = case.settle(case.build())

    for order in (resting, settled):
        assert order.status is not OrderStatus.PENDING, f"{case.name}: submit left it unsent"
        assert advance(OrderStatus.PENDING, order.status) is order.status, (
            f"{case.name}: {order.status} is not reachable from PENDING on the lifecycle graph"
        )

    assert resting.status in RESTING, f"{case.name}: resting order came back {resting.status}"
    assert settled.status in TERMINAL, f"{case.name}: settled order came back {settled.status}"


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_open_orders_contains_the_resting_order(case: BrokerCase) -> None:
    """Boot-reconcile (qs-lve.3) diffs ``open_orders()`` against the local TradeDB before the
    first tick, so an order the venue is holding but this set omits is exactly how a live
    engine double-submits — the failure mode a real Alpaca probe hit in 2026-07."""
    broker = case.build()
    resting = case.rest(broker)

    open_ids = {o.id for o in broker.open_orders()}
    assert resting.id in open_ids, f"{case.name}: a resting order is invisible to open_orders()"

    for order in broker.open_orders():
        assert order.status not in TERMINAL, f"{case.name}: open_orders() returned {order.status}"
        assert order.id, f"{case.name}: an open order with no venue id cannot be cancelled"
        assert order.client_id, f"{case.name}: no client_id to reconcile against the local book"
        assert broker.supports(order.symbol), (
            f"{case.name}: open_orders() reported {order.symbol}, a market it does not claim"
        )


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_open_orders_drops_a_terminal_order(case: BrokerCase) -> None:
    """The other half: a filled order left in the open set would make a kill sweep try to
    cancel it, and boot-reconcile believe there is exposure still working."""
    broker = case.build()
    settled = case.settle(broker)
    assert settled.id not in {o.id for o in broker.open_orders()}


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_terminal_status_is_never_overwritten(case: BrokerCase) -> None:
    """Order state is monotone (qs-p6sx, #635): once terminal, later traffic may not walk it
    back. Re-submitting is the uniform way to deliver "later traffic" to all four — a retry
    after a timeout, or a reconcile loop re-sending a recovered order. The in-memory venues
    answer it from their own registry (retry-safe submit); the venue adapters answer it by
    routing the venue's reply through :func:`~quant.broker.order_state.advance`, which ignores
    a status it cannot reach rather than regressing.
    """
    broker = case.build()
    settled = case.settle(broker)
    before = settled.status
    assert before in TERMINAL

    again = broker.submit(settled)
    assert again.status is before, f"{case.name}: {before} was overwritten with {again.status}"
    assert again.status in TERMINAL


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_cancel_of_an_unknown_order_fails_loudly(case: BrokerCase) -> None:
    """A cancel that quietly does nothing is worse than one that raises: the caller believes
    the exposure is gone. All four fail; the exception TYPE is venue-specific by construction
    (``LookupError`` from the in-memory venues, the vendor SDK's own error propagated
    untouched by the live adapters), so the shared contract is "raises", not "raises the same
    class". The live half of that is the real assertion: the fake venue raises, and an adapter
    that swallowed it would return ``None`` here and fail.
    """
    broker = case.build()
    with pytest.raises(case.cancel_error):
        broker.cancel("no-such-order-id")


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_positions_round_trip_with_the_declared_shape(case: BrokerCase) -> None:
    """Position sizing, risk and reconcile all read this list, so what crosses the seam must
    be OUR model, not the vendor's object graph.

    The float assertions are cheaper than they look — ``Position`` is a pydantic model, so a
    vendor ``str`` would already have been coerced by the time it gets here. What they do
    catch is a raw vendor/numpy value reaching a caller that will do arithmetic on it, a NaN
    from a missing price silently poisoning equity, and ``market_price`` losing its optional
    (the one field a venue legitimately cannot always answer). ``supports`` closes the loop:
    a position in a market this broker does not claim cannot be routed a closing order.
    """
    broker = case.build()
    positions = broker.positions()

    assert isinstance(positions, list)
    assert positions, f"{case.name}: the case must seed a position for this probe to mean anything"
    for pos in positions:
        assert isinstance(pos, Position)
        assert isinstance(pos.symbol, Symbol)
        assert type(pos.qty) is float and math.isfinite(pos.qty)
        assert type(pos.avg_price) is float and math.isfinite(pos.avg_price)
        assert pos.market_price is None or (
            type(pos.market_price) is float and math.isfinite(pos.market_price)
        )
        assert broker.supports(pos.symbol), (
            f"{case.name}: reported a position in {pos.symbol}, a market it does not claim"
        )


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_account_round_trip_with_the_declared_shape(case: BrokerCase) -> None:
    """``account()`` is the sizing input, and ``equity - margin_used()`` is what a margined
    venue can actually deploy (qs-cob3) — both must be plain finite floats, and the embedded
    position list must be the same book ``positions()`` reports rather than a second answer."""
    broker = case.build()
    acct = broker.account()

    assert isinstance(acct, Account)
    assert type(acct.cash) is float and math.isfinite(acct.cash)
    assert type(acct.equity) is float and math.isfinite(acct.equity)
    assert isinstance(acct.currency, str) and acct.currency

    margin = broker.margin_used()
    assert type(margin) is float and math.isfinite(margin) and margin >= 0.0

    assert {str(p.symbol) for p in acct.positions} == {str(p.symbol) for p in broker.positions()}
