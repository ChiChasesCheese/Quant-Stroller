"""`quant kill` — the independent aggregate cancel/flatten CLI (qs-nl2f).

Hermetic: `build_kill_router` is patched to return a router over fake brokers, so no
config/network/keys are touched. What matters is the CLI contract: --cancel-only is
the safe default (never touches positions), --flatten requires --yes, any failure
exits non-zero, and the "uncovered venues" (Nautilus TradingNode/IBKR) caveat is
always surfaced rather than silently implying full coverage.
"""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from quant.broker.base import BaseBroker
from quant.cli import cli
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")


def _order(client_id: str, order_id: str | None = None) -> Order:
    return Order(
        id=order_id,
        client_id=client_id,
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=100.0,
        status=OrderStatus.OPEN,
    )


class FakeBroker(BaseBroker):
    name = "fake"
    supported_markets = ("us.stock",)

    def __init__(
        self,
        *,
        open_orders: list[Order] | None = None,
        positions: list[Position] | None = None,
        cancel_fails: set[str] | None = None,
    ) -> None:
        self._open_orders = open_orders or []
        self._positions = positions or []
        self._cancel_fails = cancel_fails or set()
        self.canceled: list[str] = []
        self.submitted: list[Order] = []

    def submit(self, order: Order) -> Order:
        self.submitted.append(order)
        order.id = order.id or "fl-1"
        order.status = OrderStatus.FILLED
        return order

    def cancel(self, order_id: str) -> None:
        if order_id in self._cancel_fails:
            raise RuntimeError("cancel rejected by venue")
        self.canceled.append(order_id)

    def positions(self) -> list[Position]:
        return self._positions

    def account(self) -> Account:
        return Account(cash=0.0, equity=0.0, positions=self._positions)

    def open_orders(self) -> list[Order]:
        return self._open_orders


def _patch_router(monkeypatch, router: BrokerRouter) -> None:
    monkeypatch.setattr("quant.execution.broker_factory.build_kill_router", lambda **_: router)


def test_kill_cancel_only_is_the_default_and_cancels_open_orders(monkeypatch) -> None:
    broker = FakeBroker(
        open_orders=[_order("c1", order_id="o1")],
        positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)],
    )
    _patch_router(monkeypatch, BrokerRouter([broker]))

    result = CliRunner().invoke(cli, ["kill"])

    assert result.exit_code == 0, result.output
    assert broker.canceled == ["o1"]
    assert broker.submitted == []  # cancel-only never touches positions
    assert "cancel-only" in result.output
    assert "fake" in result.output


def test_kill_flatten_without_yes_refuses_and_exits_nonzero(monkeypatch) -> None:
    broker = FakeBroker(positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)])
    _patch_router(monkeypatch, BrokerRouter([broker]))

    result = CliRunner().invoke(cli, ["kill", "--flatten"])

    assert result.exit_code != 0
    assert "--yes" in result.output
    assert broker.submitted == []  # refused before ever building/calling the router


def test_kill_flatten_with_yes_cancels_then_closes_positions(monkeypatch) -> None:
    broker = FakeBroker(
        open_orders=[_order("c1", order_id="o1")],
        positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)],
    )
    _patch_router(monkeypatch, BrokerRouter([broker]))

    result = CliRunner().invoke(cli, ["kill", "--flatten", "--yes"])

    assert result.exit_code == 0, result.output
    assert broker.canceled == ["o1"]
    assert len(broker.submitted) == 1
    assert broker.submitted[0].side == OrderSide.SELL
    assert broker.submitted[0].qty == 5.0
    assert "[cancel]" in result.output
    assert "[flatten]" in result.output


def test_kill_flatten_with_trade_db_path_journals_book_kill(monkeypatch, tmp_path: Path) -> None:
    """qs-offm: --trade-db-path lets an operator recover the flatten's closing
    orders in the same audit trail a book's normal rebalance uses, tagged as
    coming from the kill switch."""
    broker = FakeBroker(positions=[Position(symbol=AAPL, qty=5.0, avg_price=100.0)])
    _patch_router(monkeypatch, BrokerRouter([broker]))
    db_path = tmp_path / "kill.db"

    result = CliRunner().invoke(
        cli, ["kill", "--flatten", "--yes", "--trade-db-path", str(db_path)]
    )

    assert result.exit_code == 0, result.output
    assert len(broker.submitted) == 1
    db = TradeDB(db_path)
    (order_id,) = [o.id for o in db.orders() if o.id is not None]
    assert db.book_of(order_id) == "kill"


def test_kill_cancel_only_ignores_trade_db_path(monkeypatch, tmp_path: Path) -> None:
    """Cancel-only mode creates no new order -- there's nothing to journal, and
    passing --trade-db-path must not change cancel-only's behavior."""
    broker = FakeBroker(open_orders=[_order("c1", order_id="o1")])
    _patch_router(monkeypatch, BrokerRouter([broker]))
    db_path = tmp_path / "kill.db"

    result = CliRunner().invoke(cli, ["kill", "--trade-db-path", str(db_path)])

    assert result.exit_code == 0, result.output
    assert broker.canceled == ["o1"]
    assert broker.submitted == []


def test_kill_exits_nonzero_when_any_broker_reports_a_failure(monkeypatch) -> None:
    broker = FakeBroker(open_orders=[_order("c1", order_id="o1")], cancel_fails={"o1"})
    _patch_router(monkeypatch, BrokerRouter([broker]))

    result = CliRunner().invoke(cli, ["kill"])

    assert result.exit_code != 0
    assert "FAILED o1" in result.output


def test_kill_always_reports_uncovered_venues(monkeypatch) -> None:
    _patch_router(monkeypatch, BrokerRouter([FakeBroker()]))
    result = CliRunner().invoke(cli, ["kill"])
    assert result.exit_code == 0, result.output
    assert "uncovered venues" in result.output
    assert "TradingNode" in result.output


def test_kill_json_output_is_machine_readable(monkeypatch) -> None:
    import json

    broker = FakeBroker(open_orders=[_order("c1", order_id="o1")])
    _patch_router(monkeypatch, BrokerRouter([broker]))

    result = CliRunner().invoke(cli, ["kill", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["cancel"][0]["broker"] == "fake"
    assert payload["cancel"][0]["succeeded"] == ["o1"]
    assert any("TradingNode" in v for v in payload["uncovered_venues"])
