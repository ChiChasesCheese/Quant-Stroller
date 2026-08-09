"""BrokerRouter.cancel_all / flatten_all — the aggregate kill sweep (qs-nl2f).

Tests-as-spec, hermetic (fake brokers, zero network). The point under test: the sweep
discovers targets via each broker's ``open_orders()``/``account()`` -- NOT the router's
``_order_broker`` process-memory map, which a kill run in a fresh process (the ``quant
kill`` CLI) never populated -- and is best-effort across brokers: one broker raising
never stops the rest, and every per-order failure is reported rather than raised.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.router import BrokerRouter, MixedCurrencyAccountError
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")
BTC = Symbol.parse("crypto.spot.BTC/USDT")


def _order(client_id: str, symbol: Symbol = AAPL, order_id: str | None = None) -> Order:
    return Order(
        id=order_id,
        client_id=client_id,
        symbol=symbol,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=100.0,
        status=OrderStatus.OPEN,
    )


class FakeBroker(BaseBroker):
    """A broker whose open_orders/positions/cancel/submit behavior is fully wired by
    the test -- no venue, no state machine, just the surface BrokerRouter needs."""

    def __init__(
        self,
        name: str,
        *,
        markets: tuple[str, ...] = ("us.stock",),
        open_orders: list[Order] | None = None,
        positions: list[Position] | None = None,
        cancel_fails: set[str] | None = None,
        open_orders_error: Exception | None = None,
        account_error: Exception | None = None,
        submit_error_for: set[str] | None = None,
        submit_rejects_for: set[str] | None = None,
        account: Account | None = None,
    ) -> None:
        self.name = name
        self.supported_markets = markets
        self._open_orders = open_orders or []
        self._positions = positions or []
        self._cancel_fails = cancel_fails or set()
        self._open_orders_error = open_orders_error
        self._account_error = account_error
        self._submit_error_for = submit_error_for or set()
        self._submit_rejects_for = submit_rejects_for or set()
        self._account = account
        self.canceled: list[str] = []
        self.submitted: list[Order] = []

    def submit(self, order: Order) -> Order:
        self.submitted.append(order)
        key = str(order.symbol)
        if key in self._submit_error_for:
            raise RuntimeError(f"venue down for {key}")
        order.id = order.id or f"fl-{key}"
        if key in self._submit_rejects_for:
            order.status = OrderStatus.REJECTED
        else:
            order.status = OrderStatus.FILLED
        return order

    def cancel(self, order_id: str) -> None:
        if order_id in self._cancel_fails:
            raise RuntimeError(f"cancel failed for {order_id}")
        self.canceled.append(order_id)

    def positions(self) -> list[Position]:
        return self._positions

    def account(self) -> Account:
        if self._account_error is not None:
            raise self._account_error
        if self._account is not None:
            return self._account.model_copy(update={"positions": self._positions})
        return Account(cash=0.0, equity=0.0, positions=self._positions)

    def open_orders(self) -> list[Order]:
        if self._open_orders_error is not None:
            raise self._open_orders_error
        return self._open_orders


# ------------------------------------------------------------------ cancel_all


def test_cancel_all_discovers_via_open_orders_not_order_broker_memory() -> None:
    """The router never saw these submits (a fresh-process kill scenario) -- cancel_all
    must still find and cancel them via open_orders(), not the empty _order_broker map."""
    broker = FakeBroker("paper", open_orders=[_order("c1", order_id="o1")])
    router = BrokerRouter([broker])
    assert router._order_broker == {}  # nothing was ever submitted through this router

    results = router.cancel_all()

    assert len(results) == 1
    assert results[0].broker == "paper"
    assert results[0].attempted == 1
    assert results[0].succeeded == ["o1"]
    assert results[0].failed == []
    assert results[0].ok is True
    assert broker.canceled == ["o1"]


def test_cancel_all_sweeps_every_configured_broker() -> None:
    b1 = FakeBroker("alpaca", open_orders=[_order("c1", order_id="o1")])
    b2 = FakeBroker(
        "ccxt", markets=("crypto.spot",), open_orders=[_order("c2", BTC, order_id="o2")]
    )
    router = BrokerRouter([b1, b2])

    results = router.cancel_all()

    by_broker = {r.broker: r for r in results}
    assert by_broker["alpaca"].succeeded == ["o1"]
    assert by_broker["ccxt"].succeeded == ["o2"]


def test_cancel_all_is_best_effort_one_order_failure_does_not_stop_the_rest() -> None:
    broker = FakeBroker(
        "paper",
        open_orders=[
            _order("c1", order_id="o1"),
            _order("c2", order_id="o2"),
            _order("c3", order_id="o3"),
        ],
        cancel_fails={"o2"},
    )
    router = BrokerRouter([broker])

    (result,) = router.cancel_all()

    assert result.attempted == 3
    assert result.succeeded == ["o1", "o3"]
    assert result.failed == [("o2", "cancel failed for o2")]
    assert result.ok is False


def test_cancel_all_is_best_effort_one_broker_failure_does_not_stop_the_others() -> None:
    broken = FakeBroker("down-venue", open_orders_error=RuntimeError("network partition"))
    healthy = FakeBroker("paper", open_orders=[_order("c1", order_id="o1")])
    router = BrokerRouter([broken, healthy])

    results = router.cancel_all()

    by_broker = {r.broker: r for r in results}
    assert by_broker["down-venue"].error == "network partition"
    assert by_broker["down-venue"].attempted == 0
    assert by_broker["down-venue"].ok is False
    assert by_broker["paper"].succeeded == ["o1"]
    assert by_broker["paper"].ok is True


def test_cancel_all_reports_orders_with_no_venue_id_as_failed() -> None:
    orphan = _order("c1")  # id=None: never actually reached the venue
    broker = FakeBroker("paper", open_orders=[orphan])
    router = BrokerRouter([broker])

    (result,) = router.cancel_all()

    assert result.succeeded == []
    assert result.failed == [("c1", "order has no venue id — cannot cancel")]


def test_cancel_all_on_empty_broker_reports_zero_attempted() -> None:
    router = BrokerRouter([FakeBroker("paper")])
    (result,) = router.cancel_all()
    assert result.attempted == 0
    assert result.ok is True


# ------------------------------------------------------------------ flatten_all


def test_flatten_all_cancels_then_submits_reduce_only_market_orders_per_broker() -> None:
    broker = FakeBroker(
        "paper",
        open_orders=[_order("c1", order_id="o1")],
        positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)],
    )
    router = BrokerRouter([broker])

    result = router.flatten_all()

    assert result.ok is True
    assert result.cancel[0].succeeded == ["o1"]
    assert len(broker.submitted) == 1
    flatten_order = broker.submitted[0]
    assert flatten_order.side == OrderSide.SELL  # closes a long
    assert flatten_order.type == OrderType.MARKET
    assert flatten_order.qty == 5.0
    assert result.flatten[0].succeeded == [f"fl-{AAPL}"]


def test_flatten_all_submits_directly_to_the_owning_broker_not_by_symbol_routing() -> None:
    """Two brokers can both nominally support the same market (e.g. two paper venues in
    a paper-mode kill router). Routing the closing order by symbol (for_symbol) could
    hand it to whichever broker matches FIRST -- not necessarily the one actually
    holding the position. flatten_all must submit to the SAME broker whose account()
    it just read."""
    holder = FakeBroker("paper-a", positions=[Position(symbol=AAPL, qty=3.0, avg_price=100.0)])
    empty = FakeBroker("paper-b", positions=[])
    router = BrokerRouter([holder, empty])

    router.flatten_all()

    assert len(holder.submitted) == 1
    assert holder.submitted[0].qty == 3.0
    assert empty.submitted == []


def test_flatten_all_short_position_closes_with_a_buy() -> None:
    broker = FakeBroker("paper", positions=[Position(symbol=AAPL, qty=-4.0, avg_price=100.0)])
    router = BrokerRouter([broker])
    router.flatten_all()
    assert broker.submitted[0].side == OrderSide.BUY
    assert broker.submitted[0].qty == 4.0


def test_flatten_all_is_best_effort_across_brokers() -> None:
    broken = FakeBroker("down-venue", account_error=RuntimeError("key revoked"))
    healthy = FakeBroker("paper", positions=[Position(symbol=AAPL, qty=1.0, avg_price=100.0)])
    router = BrokerRouter([broken, healthy])

    result = router.flatten_all()

    by_broker = {r.broker: r for r in result.flatten}
    assert by_broker["down-venue"].error == "key revoked"
    assert by_broker["paper"].ok is True
    assert result.ok is False


def test_flatten_all_reports_submit_exception_without_stopping_other_positions() -> None:
    broker = FakeBroker(
        "paper",
        positions=[
            Position(symbol=AAPL, qty=1.0, avg_price=100.0),
            Position(symbol=BTC, qty=2.0, avg_price=50.0),
        ],
        submit_error_for={str(BTC)},
    )
    router = BrokerRouter([broker])

    result = router.flatten_all()

    (flatten_result,) = result.flatten
    assert flatten_result.attempted == 2
    assert flatten_result.succeeded == [f"fl-{AAPL}"]
    assert flatten_result.failed == [(str(BTC), "venue down for crypto.spot.BTC/USDT")]


def test_flatten_all_counts_a_rejected_close_as_a_failure() -> None:
    broker = FakeBroker(
        "paper",
        positions=[Position(symbol=AAPL, qty=1.0, avg_price=100.0)],
        submit_rejects_for={str(AAPL)},
    )
    router = BrokerRouter([broker])

    result = router.flatten_all()

    (flatten_result,) = result.flatten
    assert flatten_result.succeeded == []
    assert flatten_result.failed == [(str(AAPL), "broker rejected the flatten order")]


def test_flatten_all_no_positions_submits_nothing() -> None:
    router = BrokerRouter([FakeBroker("paper")])
    result = router.flatten_all()
    assert result.flatten[0].attempted == 0
    assert result.ok is True


def test_flatten_all_journals_to_trade_db_with_book_kill(tmp_path: Path) -> None:
    """qs-offm: an operator running --flatten with --trade-db-path gets the closing
    orders into the SAME audit trail a book's normal rebalance uses, tagged as
    coming from the kill switch (not a book's regular target-weight reconcile)."""
    broker = FakeBroker("paper", positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)])
    router = BrokerRouter([broker])
    db = TradeDB(tmp_path / "kill.db")

    result = router.flatten_all(trade_db=db)

    assert result.ok is True
    (order_id,) = result.flatten[0].succeeded
    assert db.book_of(order_id) == "kill"


def test_flatten_all_without_trade_db_journals_nothing(tmp_path: Path) -> None:
    """Default (no trade_db=) keeps pre-qs-offm behavior: flatten_all writes nothing
    durable on its own -- unaffected callers see no new side effect."""
    broker = FakeBroker("paper", positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)])
    router = BrokerRouter([broker])

    result = router.flatten_all()

    assert result.ok is True  # no trade_db passed -> no journaling attempted, no crash


def test_flatten_all_rejected_close_is_not_journaled(tmp_path: Path) -> None:
    broker = FakeBroker(
        "paper",
        positions=[Position(symbol=AAPL, qty=1.0, avg_price=100.0)],
        submit_rejects_for={str(AAPL)},
    )
    router = BrokerRouter([broker])
    db = TradeDB(tmp_path / "kill.db")

    router.flatten_all(trade_db=db)

    assert db.orders() == []  # rejected close never reached the venue -- nothing to journal


def test_flatten_all_never_calls_risk_check() -> None:
    """qs-cyre / #591: exit paths must stay open through REDUCING and HALTED alike -- a
    kill-triggered flatten must not be gated by the same checker a kill exists to
    bypass. Proven structurally: RiskManager.check has no call site in flatten_all
    (grep the module), and a FakeBroker with no risk plumbing at all still flattens."""
    broker = FakeBroker("paper", positions=[Position(symbol=AAPL, qty=1.0, avg_price=100.0)])
    router = BrokerRouter([broker])
    result = router.flatten_all()
    assert result.ok is True
    import inspect

    from quant.execution import router as router_module

    src = inspect.getsource(router_module.BrokerRouter.flatten_all)
    assert "risk.check(" not in src


# ------------------------------------------------ account() aggregation (qs-e1nu.8)


def _account_broker(name: str, *, cash: float, currency: str) -> FakeBroker:
    b = FakeBroker(name, account=Account(cash=cash, equity=cash, currency=currency))
    return b


def test_router_account_sums_venues_in_the_same_currency() -> None:
    """Multi-venue aggregation is the feature; it must survive the currency guard."""
    router = BrokerRouter(
        [
            _account_broker("a", cash=60_000.0, currency="USD"),
            _account_broker("b", cash=40_000.0, currency="USD"),
        ]
    )

    acct = router.account()

    assert acct.equity == 100_000.0
    assert acct.cash == 100_000.0
    assert acct.currency == "USD"


def test_router_account_refuses_to_sum_different_currencies() -> None:
    """qs-e1nu.8: this loop used to add a JPY equity to a USD one and let the LAST
    broker's ``currency`` label the total — an equity in no currency at all, which both
    ``LiveEngine.tick`` (target notional) and ``RiskManager`` (exposure %) size orders
    off. Converting needs an FX rate with a source and an as-of; inventing one inside a
    broker router would put an unaudited price in the sizing path, so this refuses."""
    router = BrokerRouter(
        [
            _account_broker("usd-venue", cash=100_000.0, currency="USD"),
            _account_broker("jpy-venue", cash=100_000.0, currency="JPY"),
        ]
    )

    with pytest.raises(MixedCurrencyAccountError, match="different currencies"):
        router.account()


def test_a_single_venue_in_a_non_usd_currency_is_fine() -> None:
    """The guard is about MIXING, not about USD. A JPY-only book aggregates normally."""
    router = BrokerRouter([_account_broker("jpy-venue", cash=1_000_000.0, currency="JPY")])

    acct = router.account()

    assert acct.currency == "JPY"
    assert acct.equity == 1_000_000.0
