"""The order client_id reuses ``live-{key}`` every tick and is never sent to the venue (qs-rnyt).

When the ticket was filed (main @ 6ea56391) ``LiveEngine.tick`` gave every order a ``client_id``
of ``f"live-{key}"`` (``execution/engine.py:303/311``): for the same instrument, today's order
and tomorrow's order carry the **same id**. It is therefore not a per-decision idempotency key
-- as soon as ``TradeDB.record_submit`` (which books by ``client_id``) is wired up, the second
day's order would merge into the first day's row.

More important is the venue side: when ``AlpacaBroker.submit`` builds ``MarketOrderRequest`` /
``LimitOrderRequest`` it passes no ``client_order_id``, and the ``params`` of
``CCXTBroker.submit`` contain no ``clientOrderId`` -- both parse this field only on **read-back**.
So after a timeout or a disconnect there is no way to ask the venue whether "this order was
actually placed", and a retry could place it twice.

The probe has three claims plus positive controls, none touching the network (the venue clients
are mocks that intercept the request).

**Fixed**: the ``LiveEngine`` id is now produced by ``decision_client_id(scope, tick_seq, key)``
-- a hash of (run scope, tick sequence number, instrument), ``q`` + 24 hex digits, valid for
both OKX and Alpaca; recomputing the same decision gives the same id, and other decisions all
differ. ``venue_client_id`` sends a compliant id as Alpaca's ``client_order_id`` / CCXT's
``clientOrderId``, and a non-compliant one (the old format, external callers) is still not sent.
The xfail has been removed, and the tests below are now evergreen regression guards.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from quant.broker.ccxt_broker import CCXTBroker
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.policy import ExecutionPolicy
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB
from quant.papertrack import BookSpec, Schedule
from quant.scheduler.flows.daily import _run_book_path, book_client_id_scope

AAPL = Symbol.parse("us.stock.AAPL")
BTC = Symbol.parse("crypto.spot.BTC/USDT")

#: An id valid for both OKX (``clOrdId``: 1-32 alphanumerics) and Alpaca (<= 128 characters).
_VENUE_SAFE_ID = "q0123456789abcdef01234567"


def _paper_engine() -> LiveEngine:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    risk = RiskManager(max_position_pct=1.0, max_gross_exposure=2.0)
    return LiveEngine(
        BrokerRouter([broker]),
        risk,
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )


def _duplicates(ids: list[str]) -> set[str]:
    """Detector: a client_id that appears more than once among the same batch of decisions."""
    seen: set[str] = set()
    dup: set[str] = set()
    for cid in ids:
        (dup if cid in seen else seen).add(cid)
    return dup


def _alpaca_sent_client_id(client: MagicMock) -> object:
    """Detector: the ``client_order_id`` we really sent to the venue in the intercepted Alpaca
    request."""
    req = client.submit_order.call_args.args[0]
    return getattr(req, "client_order_id", None)


def _ccxt_sent_client_id(exchange: MagicMock) -> object:
    """Detector: the ``clientOrderId`` carried in ``params`` of the intercepted ``create_order``
    call."""
    params = exchange.create_order.call_args.args[5]
    return params.get("clientOrderId")


def _alpaca_broker(client: MagicMock):  # type: ignore[no-untyped-def]
    from quant.broker import alpaca as alpaca_mod

    cfg = MagicMock(alpaca_api_key="k", alpaca_api_secret="s", alpaca_base_url="paper-api")
    with (
        patch.object(alpaca_mod, "settings", return_value=cfg),
        patch("alpaca.trading.client.TradingClient", return_value=client),
    ):
        return alpaca_mod.AlpacaBroker()


def _ccxt_broker(exchange: MagicMock) -> CCXTBroker:
    mkt = {
        "symbol": "BTC/USDT",
        "precision": {"amount": 0.001, "price": 0.01},
        "limits": {"amount": {"min": None, "max": None}, "cost": {"min": None, "max": None}},
    }
    exchange.markets = {"BTC/USDT": mkt}
    exchange.market = MagicMock(return_value=mkt)
    exchange.amount_to_precision = MagicMock(side_effect=lambda _s, a: str(float(a)))
    exchange.price_to_precision = MagicMock(side_effect=lambda _s, p: str(float(p)))
    exchange.create_order.return_value = {"id": "o1", "filled": 0.0, "average": None}
    with patch("ccxt.okx", return_value=exchange):
        return CCXTBroker(exchange="okx", api_key="k", api_secret="s", sandbox=False)


def test_two_ticks_on_the_same_symbol_get_distinct_client_ids() -> None:
    """Two decisions = two ids. Otherwise neither the venue nor the local books can tell whether
    this is a retry or a new order."""
    engine = _paper_engine()
    first = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    second = engine.tick({AAPL: 100.0}, {AAPL: 0.20})
    ids = [o.client_id for o in (*first.submitted, *second.submitted)]
    assert len(ids) == 2  # each of the two ticks placed one order (open, then add)
    assert not _duplicates(ids)


def test_alpaca_request_carries_our_client_id() -> None:
    client = MagicMock()
    client.submit_order.return_value = MagicMock(
        id="a1", status="accepted", filled_qty=0.0, filled_avg_price=None
    )
    order = Order(
        client_id=_VENUE_SAFE_ID, symbol=AAPL, side=OrderSide.BUY, type=OrderType.MARKET, qty=1.0
    )
    _alpaca_broker(client).submit(order)
    assert _alpaca_sent_client_id(client) == _VENUE_SAFE_ID


def test_ccxt_params_carry_our_client_id() -> None:
    exchange = MagicMock()
    order = Order(
        client_id=_VENUE_SAFE_ID, symbol=BTC, side=OrderSide.BUY, type=OrderType.MARKET, qty=1.0
    )
    _ccxt_broker(exchange).submit(order)
    assert _ccxt_sent_client_id(exchange) == _VENUE_SAFE_ID


def test_duplicate_detector_positive_control() -> None:
    """Give the detector a known defect (today's format) and it must fire."""
    assert _duplicates(["live-us.stock.AAPL", "live-us.stock.AAPL"]) == {"live-us.stock.AAPL"}
    assert not _duplicates(["a", "b"])


def test_alpaca_reader_positive_control() -> None:
    """The reader does not always return None: for a request that carries a client_order_id by
    hand, it must read it."""
    from alpaca.trading.enums import OrderSide as AlpacaSide
    from alpaca.trading.enums import TimeInForce
    from alpaca.trading.requests import MarketOrderRequest

    client = MagicMock()
    client.submit_order(
        MarketOrderRequest(
            symbol="AAPL",
            qty=1,
            side=AlpacaSide.BUY,
            time_in_force=TimeInForce.DAY,
            client_order_id=_VENUE_SAFE_ID,
        )
    )
    assert _alpaca_sent_client_id(client) == _VENUE_SAFE_ID


def test_ccxt_reader_positive_control() -> None:
    exchange = MagicMock()
    exchange.create_order("BTC/USDT", "market", "buy", 1.0, None, {"clientOrderId": "x1"})
    assert _ccxt_sent_client_id(exchange) == "x1"


# ------------------------------------------------- the daily book path's scope (review of qs-rnyt)
_ID = re.compile(r"q[0-9a-f]{24}")


def _book(name: str = "rnyt_book") -> BookSpec:
    return BookSpec(
        name=name,
        market="us.stock",
        universe=("AAA",),
        target_weights=lambda panel, asof, field: {"AAA": 0.50},
        schedule=Schedule.daily(),
        initial_cash=100_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )


def test_book_scope_names_the_book_the_moment_and_the_utc_instant() -> None:
    spec = _book()
    t = datetime(2024, 6, 3, 16, 0, tzinfo=UTC)
    same_instant_elsewhere = t.astimezone(timezone(timedelta(hours=-4)))
    assert book_client_id_scope(spec, t, "close") == book_client_id_scope(
        spec, same_instant_elsewhere, "close"
    )
    assert book_client_id_scope(spec, t.replace(tzinfo=None), "close") == book_client_id_scope(
        spec, t, "close"
    )  # naive is read as UTC
    others = {
        book_client_id_scope(spec, t, "open"),  # another moment of the same bar
        book_client_id_scope(spec, t + timedelta(days=1), "close"),  # another day
        book_client_id_scope(_book("other"), t, "close"),  # another book
    }
    assert book_client_id_scope(spec, t, "close") not in others and len(others) == 3
    assert book_client_id_scope(spec, None, "close") is None  # wall clock: random scope


def _rebalance(tmp_path: Path, *, day: int, mark: float) -> list[str]:
    _run_book_path(
        _book(),
        cash=100_000.0,
        marks={"us.stock.AAA": mark},
        target_weights={"AAA": 0.50},
        panel=None,
        asof=None,
        mark_field="close",
        now=datetime(2024, 6, day, 16, 0, tzinfo=UTC),
        fetch_lookback_days=5,
        trade_db_path=tmp_path / "trades.db",
        fill_log_path=tmp_path / "fills.jsonl",
    )
    return [o.client_id for o in TradeDB(tmp_path / "trades.db").orders()]


def test_the_daily_book_path_issues_a_fresh_venue_safe_id_each_day(tmp_path: Path) -> None:
    _rebalance(tmp_path, day=3, mark=100.0)
    ids = _rebalance(tmp_path, day=4, mark=200.0)  # doubled mark: a genuine resize
    assert len(ids) == 2 and not _duplicates(ids)
    assert all(_ID.fullmatch(cid) for cid in ids)


def test_the_policy_path_issues_per_decision_ids_too() -> None:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=1.0, max_gross_exposure=2.0),
        policy=ExecutionPolicy(style="taker"),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    first = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    second = engine.tick({AAPL: 100.0}, {AAPL: 0.20})
    ids = [o.client_id for o in (*first.submitted, *second.submitted)]
    assert len(ids) == 2 and not _duplicates(ids)
    assert all(_ID.fullmatch(cid) for cid in ids)


def test_alpaca_limit_request_carries_our_client_id() -> None:
    client = MagicMock()
    client.submit_order.return_value = MagicMock(
        id="a1", status="accepted", filled_qty=0.0, filled_avg_price=None
    )
    order = Order(
        client_id=_VENUE_SAFE_ID,
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=99.5,
    )
    _alpaca_broker(client).submit(order)
    req = client.submit_order.call_args.args[0]
    assert _alpaca_sent_client_id(client) == _VENUE_SAFE_ID
    assert float(req.limit_price) == 99.5
