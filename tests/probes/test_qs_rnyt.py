"""下单 client_id 每个 tick 都复用 ``live-{key}``,且从不发给 venue(qs-rnyt)。

立票时(main @ 6ea56391)``LiveEngine.tick`` 给每张单的 ``client_id`` 是 ``f"live-{key}"``
(``execution/engine.py:303/311``):同一个标的,今天的单和明天的单是**同一个 id**。它因此不是
逐决策的幂等键 —— 一旦 ``TradeDB.record_submit``(按 ``client_id`` 记账)被接上,第二天的单会
并进第一天那一行。

更要紧的是 venue 那一侧:``AlpacaBroker.submit`` 构造 ``MarketOrderRequest`` /
``LimitOrderRequest`` 时不带 ``client_order_id``,``CCXTBroker.submit`` 的 ``params`` 里没有
``clientOrderId`` —— 两者都只在**读回**时解析这个字段。于是一次超时或断线之后,没有任何办法
向 venue 查证「这张单到底下没下」,重试就可能下两次。

探针三条主张 + 阳性对照,全部不碰网络(venue 客户端用 mock 截获请求)。

**已修复**:``LiveEngine`` 的 id 改由 ``decision_client_id(scope, tick_seq, key)`` 生成 ——
(运行 scope, tick 序号, 标的) 的哈希,``q`` + 24 位十六进制,对 OKX/Alpaca 都合法;同一决策
重算得到同一个 id,其他决策各不相同。``venue_client_id`` 把合规的 id 作为 Alpaca 的
``client_order_id`` / CCXT 的 ``clientOrderId`` 发出去,不合规的(旧格式、外部调用方)
照旧不发。xfail 已摘,下面几条现在是常绿的回归守卫。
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

#: 一个对 OKX(``clOrdId``:1-32 位字母数字)和 Alpaca(≤128 字符)都合法的 id。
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
    """检测器:同一批决策里出现过不止一次的 client_id。"""
    seen: set[str] = set()
    dup: set[str] = set()
    for cid in ids:
        (dup if cid in seen else seen).add(cid)
    return dup


def _alpaca_sent_client_id(client: MagicMock) -> object:
    """检测器:截获的 Alpaca 请求里,我们真正发给 venue 的 ``client_order_id``。"""
    req = client.submit_order.call_args.args[0]
    return getattr(req, "client_order_id", None)


def _ccxt_sent_client_id(exchange: MagicMock) -> object:
    """检测器:截获的 ``create_order`` 调用里,``params`` 携带的 ``clientOrderId``。"""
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
    """两次决策 = 两个 id。否则 venue 和本地账都分不清这是重试还是一张新单。"""
    engine = _paper_engine()
    first = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    second = engine.tick({AAPL: 100.0}, {AAPL: 0.20})
    ids = [o.client_id for o in (*first.submitted, *second.submitted)]
    assert len(ids) == 2  # 两个 tick 各下了一张(先建仓,再加仓)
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
    """给检测器一个已知的缺陷(今天的格式),它必须响。"""
    assert _duplicates(["live-us.stock.AAPL", "live-us.stock.AAPL"]) == {"live-us.stock.AAPL"}
    assert not _duplicates(["a", "b"])


def test_alpaca_reader_positive_control() -> None:
    """读回器不是永远返回 None:手工带上 client_order_id 的请求,它必须读得到。"""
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
