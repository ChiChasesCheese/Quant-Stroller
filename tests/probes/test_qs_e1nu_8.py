"""venue_mode 这个开关在生产 book 路径上够不着 —— 外加四处已复核的执行面残余(qs-e1nu.8)。

**文件名**:票号 ``qs-e1nu.8`` 经 ``quant.probes.probe_path`` 的机械映射会得到带点号的
``test_qs_e1nu.8.py`` —— pytest 收集不了(模块名不能带点)。沿用 ``test_qs_e1nu_1.py``
的仓内约定统一成下划线;该票 type=task,不受 ``test_every_bug_claim_has_a_probe``
的 bug 闸管辖,命名分歧无副作用。

--------------------------------------------------------------------------------
主张(立票时 main @ 0a0dbb4f 复核,#649 已合)
--------------------------------------------------------------------------------

**(a) ADR-0008 的唯一 venue 开关,在唯一的生产 book 例程上不可达。**
``scheduler/flows/daily._run_book_path`` —— ``daily_flow(book=...)`` 的全部实体 ——
无条件 ``PaperBroker(...)``(:1072/:1076)。``resolve_brokers`` 在本模块的唯一触达点
是 ``book_engine``(:499),而它的唯一调用者 ``rebalance_book`` 只在
``broker is None``(:603)时才走那一支 —— ``_run_book_path`` 总是把自己造的
``PaperBroker`` 传下去,所以那一支在生产里永不执行。``place_book_orders``(:714)
对非 ``PaperBroker`` 直接 ``TypeError``,把这条路径钉死在 paper 上。
后果:把 ``VENUE_MODE`` 设成 ``sandbox``/``live`` 的操作员,得到的是一次**读起来完全成功
的模拟成交** —— 不是拒绝,不是告警,是假的 ok=True。

**(b1) BootClearance 不绑它清过的 router,也没有新鲜度。**(#649 复审 F4 移交)
``cleared_at`` 无人读;``venue_snapshot`` 里没有任何 venue 身份。「对的是别的 venue」
和「几小时前对的」都能构造。且 ``dataclasses.replace`` 能把具名豁免升级成伪造的真
clearance(``_seal`` 原样带过)—— boot_reconcile 模块 docstring 自己写明这是留给
qs-e1nu.8 的洞:「the natural qs-e1nu.8 spelling ``assert clearance.reconciled``
in front of a live venue turns it into a real bypass」。本票正是要写那个 reader。

**(b2) 「挂单」两个定义不对称。**(#649 复审 F5 移交)
``TradeDB.open_orders()`` 返回一切非终态(含 ``SUBMITTED``)且**不按 book 过滤**;
``PaperBroker.open_orders()`` 只返回 ``OPEN``。而 ``BaseBroker.open_orders`` 的 ABC
docstring 自己写的是「resting / **in-flight** orders — the set startup boot-reconcile
diffs against the local TradeDB」—— 出格的是 PaperBroker。今天不炸只因为生产 book 路径
走的是 MARKET(直接 FILLED,终态),``record`` 也只写 ``orders`` 不写
``order_lifecycle``;上 ``ExecutionPolicy``(LIMIT/post_only)或两书共用一个
``trade_db_path`` 之日起,每 tick 都是假 HALT。

**(c) HALT 日 flow 状态仍读绿。** ``daily_flow`` 的 HALT 只落在
``book-rebalance`` 这一条 ``RoutineResult`` 上;值班看 flow 级别看不到任何红。

**(d) heartbeat 绕过 ProtectionManager。** ``execution/heartbeat.py:47`` 直调
``engine.tick``;papertrack(``track.py:206``)与 daily 两条路径都走 ``protected_tick``。
同一个引擎,换个驱动器就少一层保护。

**(e) ``BrokerRouter.account()`` 跨币种静默相加。** ``router.py:107-118``
``eq += a.equity`` 且 ``ccy = a.currency`` 最后写者赢 —— USD 账户 + JPY 账户得到一个
数值加总、币种随机的 ``Account``。``LiveEngine.tick`` 拿它算目标名义金额,
``RiskManager`` 拿它算敞口百分比。

--------------------------------------------------------------------------------
探针形状
--------------------------------------------------------------------------------

每条主张配一条阳性对照:**给它一个已知的缺陷,它响不响**。零网络、零真实 venue ——
``venue_mode='sandbox'`` 的那一条靠「没配 key ⇒ ``LiveBrokerConfigError``」这个既有
硬闸当探测器,所以它测的是「这条路径到底问没问 venue_mode」,而不是能不能连上交易所。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from quant.broker.base import BaseBroker
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution import boot_reconcile
from quant.execution.boot_reconcile import (
    BootClearance,
    reconcile_boot_router,
    require_aligned_boot,
)
from quant.execution.engine import LiveEngine
from quant.execution.heartbeat import LiveHeartbeat
from quant.execution.protections import (
    MaxDrawdownStop,
    ProtectionContext,
    ProtectionManager,
    protected_tick,
)
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB
from quant.papertrack import BookSpec, Schedule

AAA = Symbol.parse("us.stock.AAA")


def _spec(**overrides: Any) -> BookSpec:
    kwargs: dict[str, Any] = dict(
        name="qs_e1nu_8_probe",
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
    kwargs.update(overrides)
    return BookSpec(**kwargs)


def _run_book(tmp_path: Path, **overrides: Any) -> Any:
    """生产 book 路径的一次 tick,显式 marks/weights ⇒ 完全离线(不碰 DuckDB/网络),
    但装配、风控、``LiveEngine.tick``、``TradeDB`` 落库都是生产那一份代码。"""
    from quant.scheduler.flows.daily import _run_book_path

    kwargs: dict[str, Any] = dict(
        cash=100_000.0,
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.50},
        panel=None,
        asof=None,
        mark_field="close",
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        fetch_lookback_days=5,
        trade_db_path=tmp_path / "trades.db",
        fill_log_path=tmp_path / "fills.csv",
    )
    kwargs.update(overrides)
    return _run_book_path(_spec(), **kwargs)


@pytest.fixture
def sandbox_venue_mode(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``venue_mode='sandbox'`` 且**没有** Alpaca key —— ``resolve_brokers`` 已有的硬闸
    (``LiveBrokerConfigError``)在这里当探测器用:凡是真的问过 venue_mode 的路径,
    在这个环境下都必须拒绝,不可能悄悄成交。

    注入的是一个**显式构造的** ``Settings``,不是 ``monkeypatch.setenv`` + ``cache_clear``:
    ``Settings`` 会读仓根的 ``.env``,而开发机上那里往往真有 Alpaca key —— 靠删环境变量
    的写法在 CI 上红、在本机绿(实测),那是一条会骗人的探针。
    """
    from quant.config import Settings
    from quant.execution import broker_factory

    cfg = Settings(venue_mode="sandbox", alpaca_api_key="", alpaca_api_secret="")
    monkeypatch.setattr(broker_factory, "_settings", lambda: cfg)
    yield


class _MarkerPaper(PaperBroker):
    """一个可识别的 ``PaperBroker`` 子类 —— 让「这条路径用的是工厂给的那个 broker
    还是它自己 new 的那个」变成一个可断言的事实,而不是读代码得出的印象。"""

    name = "marker-paper"


class _CurrencyBroker(BaseBroker):
    """只回答 ``account()`` 的最小 broker:币种是构造参数。"""

    supported_markets = ("us.stock",)

    def __init__(self, name: str, *, cash: float, currency: str) -> None:
        self.name = name
        self._cash = cash
        self._currency = currency

    def submit(self, order: Order) -> Order:  # pragma: no cover - 本探针不下单
        raise NotImplementedError

    def cancel(self, order_id: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def positions(self) -> list[Position]:
        return []

    def account(self) -> Account:
        return Account(cash=self._cash, equity=self._cash, currency=self._currency, positions=[])


# ------------------------------------------------------------------ (a) venue_mode


@pytest.mark.xfail(
    strict=True,
    reason="qs-e1nu.8: _run_book_path 无条件直构 PaperBroker,resolve_brokers 够不着",
)
def test_the_production_book_path_takes_its_broker_from_the_venue_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """量的是「这条路径最后用的是谁给的 broker」,不是「某个函数存在」。

    把 ``resolve_brokers`` 换成一个返回可识别 ``PaperBroker`` 子类的替身:如果生产路径
    真的经过 venue 开关,成交就发生在替身上;如果它自己 ``PaperBroker(...)``,替身一次
    都不会被碰到 —— 而 tick 依然「成功」,这正是缺陷的形状。
    """
    import quant.scheduler.flows.daily as daily_mod

    built: list[_MarkerPaper] = []

    def _fake_resolve(market: str, **kwargs: Any) -> list[BaseBroker]:
        broker = _MarkerPaper(
            initial_cash=float(kwargs.get("initial_cash", 100_000.0)),
            slippage_bps=float(kwargs.get("slippage_bps", 0.0)),
        )
        built.append(broker)
        return [broker]

    monkeypatch.setattr(daily_mod, "resolve_brokers", _fake_resolve)
    result = _run_book(tmp_path)

    assert result.ok, "前置:这条路径本身要跑通,否则下面的断言是同义反复"
    assert built, "qs-e1nu.8: 生产 book 路径一次都没问过 venue 开关 —— 它自己 new 了 broker"
    assert built[0].positions(), (
        "qs-e1nu.8: 工厂给的 broker 建出来了却没人用它成交 —— 开关接上了但没接到位"
    )


@pytest.mark.xfail(
    strict=True,
    reason="qs-e1nu.8: venue_mode=sandbox 下生产 book 路径仍在 PaperBroker 上假成交",
)
def test_a_sandbox_venue_mode_can_never_quietly_fill_on_an_in_process_paper_broker(
    tmp_path: Path, sandbox_venue_mode: None
) -> None:
    """操作员把 ``VENUE_MODE`` 设成 ``sandbox`` 又没配 key —— 唯一可接受的结果是拒绝。

    「成交了 1 单、ok=True、其实是内存模拟」是最坏的一种结果:它比崩溃更难被发现。
    """
    from quant.execution.broker_factory import LiveBrokerConfigError

    try:
        result = _run_book(tmp_path)
    except LiveBrokerConfigError:
        return  # 拒绝 —— 这就是要的行为

    assert not result.ok, (
        f"qs-e1nu.8: venue_mode=sandbox 且无 key,生产 book 路径却报成功 "
        f"(ok={result.ok} submitted={result.n_output}) —— 成交发生在内存 PaperBroker 上"
    )
    assert result.n_output == 0


def test_the_venue_switch_itself_really_rejects_a_keyless_sandbox_positive_control(
    sandbox_venue_mode: None,
) -> None:
    """对照:探测器(``resolve_brokers`` 的 key 硬闸)在这个环境下**确实会响**。

    没有这一条,上面那条绿可能只是因为 sandbox 其实能建出 broker 来。
    """
    from quant.execution.broker_factory import LiveBrokerConfigError, resolve_brokers, venue_mode

    assert venue_mode() == "sandbox"
    with pytest.raises(LiveBrokerConfigError):
        resolve_brokers("us.stock")


def test_the_book_path_really_fills_in_paper_mode_positive_control(tmp_path: Path) -> None:
    """对照,钉住**位置**:默认(paper)下这条路径确实会装配引擎并成交。

    如果它在这些入参下提前 return(warm-up / 空 panel),上面那条「没成交」就成了同义
    反复 —— 一条从来没有能力答对的探针(qs-ge8a 的教训)。
    """
    result = _run_book(tmp_path)

    assert result.ok
    assert result.n_output >= 1


# ------------------------------------------------------- (b1) clearance 身份/新鲜度/nonce


@pytest.mark.xfail(
    strict=True, reason="qs-e1nu.8: replace 能把具名豁免升级成 reconciled=True 的伪造 clearance"
)
def test_a_replaced_exemption_cannot_pass_for_a_real_reconcile() -> None:
    """boot_reconcile 模块 docstring 自己记下的洞,轮到本票关。

    ``replace`` 把真 ``_seal`` 原样带过,于是一个从没问过 venue 的豁免可以被改写成
    ``reconciled is True`` —— import-linter 契约和 AST 闸都看不见(seal 从未被 import)。
    """
    forged = replace(
        BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
        venue_snapshot=boot_reconcile.BootReconcileResult(
            aligned=True,
            drift=boot_reconcile.ReconcileDrift(),
            venue_positions=[],
            venue_open_orders=[],
        ),
        exemption="",
    )

    assert forged.reconciled is False, (
        "qs-e1nu.8: dataclasses.replace 造出了一个自称对过账的 clearance"
    )


@pytest.mark.xfail(strict=True, reason="qs-e1nu.8: clearance 不绑 router 身份,也没有新鲜度上限")
def test_a_clearance_is_bound_to_the_router_it_cleared_and_to_when(tmp_path: Path) -> None:
    """「对的是别的 venue」和「几小时前对的」必须都过不去。

    需要一个**读**它的入口 —— 立票时全 ``src`` 没有任何地方读 ``.reconciled`` /
    ``.cleared_at`` / venue 身份,所以这条主张同时是「这个 reader 不存在」。
    """
    reader = getattr(boot_reconcile, "require_reconciled", None)
    assert reader is not None, (
        "qs-e1nu.8: 没有任何 reader 校验 clearance —— cleared_at 无人看,venue 身份根本没记"
    )

    cleared_router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])
    other_router = BrokerRouter([PaperBroker(initial_cash=50_000.0, slippage_bps=0.0)])
    clearance = require_aligned_boot(cleared_router, TradeDB(tmp_path / "probe.db"))

    reader(clearance, cleared_router)  # 同一个 router:必须通过

    with pytest.raises(Exception):  # noqa: B017 - 异常类型由修复方定义
        reader(clearance, other_router)

    with pytest.raises(Exception):  # noqa: B017
        reader(
            clearance,
            cleared_router,
            now=datetime.now(tz=UTC) + timedelta(days=30),
        )


def test_the_mint_seal_still_blocks_a_hand_built_clearance_positive_control() -> None:
    """对照:``BootClearance`` 的铸造闸本身有效 —— 上面两条红不是因为这个类形同虚设。"""
    with pytest.raises(TypeError, match="minted only by require_aligned_boot"):
        BootClearance(
            venue_snapshot=None,
            cleared_at=datetime.now(tz=UTC),
            exemption="I promise I reconciled",
            _seal=object(),  # type: ignore[arg-type]
        )


# ------------------------------------------------------------- (b2) 「挂单」定义对齐


def _limit_order(client_id: str) -> Order:
    return Order(
        client_id=client_id,
        symbol=AAA,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=10.0,
        limit_price=90.0,
        status=OrderStatus.PENDING,
    )


@pytest.mark.xfail(
    strict=True,
    reason="qs-e1nu.8: PaperBroker.open_orders 只报 OPEN,本地 SUBMITTED ⇒ 每 tick 假 HALT",
)
def test_an_unacked_order_the_paper_venue_is_holding_is_not_drift(tmp_path: Path) -> None:
    """两个「挂单」定义不对称的可执行形式。

    同一张 LIMIT 单:paper venue 手上有(``SUBMITTED``,等 ack),本地 ``TradeDB`` 也有。
    两边都知道它,``aligned`` 必须为真。今天 venue 侧只报 ``OPEN`` ⇒ 本地那条被判成
    ``missing_venue_orders``(「venue 已成交或已撤,本地是陈旧的」)—— 一个凭空造出来的
    漂移,方向 fail-closed 不危险,但它会让这本书每 tick 都 HALT。
    """
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    broker.set_mark(AAA, 100.0)
    submitted = broker.submit(_limit_order("c1"))
    assert submitted.status is OrderStatus.SUBMITTED  # 前置:确实停在未 ack 态

    db = TradeDB(tmp_path / "trades.db")
    db.record_submit(submitted)

    result = reconcile_boot_router(BrokerRouter([broker]), db)

    assert result.aligned, (
        f"qs-e1nu.8: venue 手上明明有这张单,却被判成漂移 —— {result.drift.summary()}"
    )


@pytest.mark.xfail(strict=True, reason="qs-e1nu.8: TradeDB.open_orders 无 book 过滤")
def test_two_books_sharing_one_trade_db_do_not_report_each_other_as_drift(
    tmp_path: Path,
) -> None:
    """qs-offm 给了 ``book`` 列却没给读侧过滤:共用一个 sqlite 的两本书,
    A 的在途单在 B 眼里是「本地有、venue 没有」的漂移。"""
    db = TradeDB(tmp_path / "shared.db")
    db.record_submit(_limit_order("a1"), book="book_a")
    db.record_submit(_limit_order("b1"), book="book_b")
    db.record_submit(_limit_order("legacy"))  # 无归属:必须仍然被对账看到

    mine = db.open_orders(book="book_b")  # type: ignore[call-arg]

    keys = {o.client_id for o in mine}
    assert keys == {"b1", "legacy"}, (
        f"qs-e1nu.8: book 过滤没生效(拿到 {sorted(keys)}) —— NULL 归属必须留下,别人的书必须滤掉"
    )


def test_the_local_side_really_sees_an_in_flight_order_positive_control(tmp_path: Path) -> None:
    """对照:``TradeDB.open_orders`` 确实会报出一条在途单 —— 上面两条红不是因为本地侧空。"""
    db = TradeDB(tmp_path / "trades.db")
    db.record_submit(_limit_order("c1"))

    assert [o.client_id for o in db.open_orders()] == ["c1"]


def test_a_genuinely_orphaned_local_order_is_still_drift_positive_control(tmp_path: Path) -> None:
    """对照,守住闸的**方向**:venue 手上没有的本地在途单,必须仍然算漂移。

    上面那条「未 ack 不算漂移」如果修过头(比如把 SUBMITTED 从本地侧整个丢掉),
    这条会立刻红 —— 那才是真正危险的方向。
    """
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    db = TradeDB(tmp_path / "trades.db")
    db.record_submit(_limit_order("ghost"))

    result = reconcile_boot_router(BrokerRouter([broker]), db)

    assert not result.aligned
    assert [o.client_id for o in result.drift.missing_venue_orders] == ["ghost"]


# ------------------------------------------------------------------ (c) HALT 可见性


@pytest.mark.xfail(strict=True, reason="qs-e1nu.8: HALT 只落在 book-rebalance,flow 级读绿")
def test_a_halted_day_raises_a_flow_level_signal(tmp_path: Path) -> None:
    """值班看 flow 级别时必须看得见今天这本书没交易。

    构造:day1 正常成交;然后往 ``TradeDB`` 里塞一条本书从没发过的在途单(正是
    ``TradeDB.open_orders`` 存在的意义);day2 必须 HALT —— 而 HALT 必须在
    ``book-rebalance`` **之外**再有一条 flow 级的失败信号。
    """
    from quant.scheduler.flows.daily import daily_flow

    db_path = tmp_path / "halt.db"
    spec = _spec()
    common: dict[str, Any] = dict(
        book=spec,
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.5},
        cash=100_000.0,
        run_patrol=False,
        trade_db_path=db_path,
        alert_path=tmp_path / "alerts.jsonl",
    )

    day1 = daily_flow(now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC), **common)
    assert next(r for r in day1 if r.name == "book-rebalance").ok is True

    TradeDB(db_path).record_submit(_limit_order("ghost-1"))

    day2 = daily_flow(now=datetime(2024, 6, 4, 16, 0, tzinfo=UTC), **common)
    assert next(r for r in day2 if r.name == "book-rebalance").ok is False  # 前置:确实 HALT 了

    flow_level = [r for r in day2 if r.name not in {"book-rebalance", "signals"} and not r.ok]
    assert flow_level, (
        "qs-e1nu.8: 这一天这本书一单没发,flow 层面却没有任何红 —— 值班看 flow 状态会漏"
    )


# ------------------------------------------------------------------ (d) heartbeat 保护


@pytest.mark.xfail(strict=True, reason="qs-e1nu.8: heartbeat.py:47 直调 engine.tick,绕过保护")
def test_the_heartbeat_honours_the_protection_manager(tmp_path: Path) -> None:
    """同一个引擎 + 同一个会锁住的场景,换成 heartbeat 驱动必须一样锁得住。"""
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.95, max_gross_exposure=1.0),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    db = TradeDB(tmp_path / "trades.db")
    # 已实现的、真实的回撤历史(qs-84th 之后 TradeDB 就是它的家)。
    for day, equity in ((3, 100_000.0), (4, 110_000.0), (5, 80_000.0)):
        db.save_equity_point(datetime(2024, 6, day, 16, 0, tzinfo=UTC), equity)

    hb = LiveHeartbeat(engine, db, protections=_drawdown_manager())  # type: ignore[call-arg]
    result = hb.run_once(
        {AAA: 100.0},
        {AAA: 0.50},
        now=datetime(2024, 6, 6, 16, 0, tzinfo=UTC),
        fee_bps=0.0,
    )

    assert result.submitted == [], "qs-e1nu.8: 回撤已破限,heartbeat 仍然开了新仓"
    assert str(AAA) in result.locked


def _drawdown_manager() -> ProtectionManager:
    return ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=30), lock=timedelta(days=3))]
    )


def test_that_same_scenario_really_locks_under_protected_tick_positive_control() -> None:
    """对照:这个场景在 ``protected_tick`` 下**确实**会锁 —— 上面那条红不是因为场景不成立。"""
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.95, max_gross_exposure=1.0),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    now = datetime(2024, 6, 6, 16, 0, tzinfo=UTC)
    equity = pd.Series(
        [100_000.0, 110_000.0, 80_000.0],
        index=pd.to_datetime(["2024-06-03", "2024-06-04", "2024-06-05"], utc=True),
        name="equity",
    )

    result = protected_tick(
        engine,
        _drawdown_manager(),
        marks={AAA: 100.0},
        target_weights={AAA: 0.50},
        ctx=ProtectionContext(now=now, equity=equity),
        now=now,
        fee_bps=0.0,
    )

    assert result.submitted == []
    assert str(AAA) in result.locked


def test_the_heartbeat_without_protections_still_trades_positive_control(tmp_path: Path) -> None:
    """对照,钉住**位置**:不给 manager 时 heartbeat 照常成交 —— 上面那条「没下单」
    不是因为 heartbeat 本来就不下单。"""
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.95, max_gross_exposure=1.0),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    hb = LiveHeartbeat(engine, TradeDB(tmp_path / "trades.db"))

    result = hb.run_once({AAA: 100.0}, {AAA: 0.50}, fee_bps=0.0)

    assert len(result.submitted) == 1


# --------------------------------------------------------------- (e) 跨币种账户聚合


@pytest.mark.xfail(strict=True, reason="qs-e1nu.8: router.account() 跨币种静默相加")
def test_mixing_currencies_in_one_router_is_refused_not_silently_summed() -> None:
    """USD 100k + JPY 100k ≠ 200k anything。

    ``LiveEngine.tick`` 用 ``account().equity`` 算每个目标的名义金额,``RiskManager``
    用它算敞口百分比 —— 一个把日元当美元加进去的 equity 会同时污染两者。没有汇率源就
    不该给出一个数;显式拒绝是唯一诚实的答案。
    """
    router = BrokerRouter(
        [
            _CurrencyBroker("usd-venue", cash=100_000.0, currency="USD"),
            _CurrencyBroker("jpy-venue", cash=100_000.0, currency="JPY"),
        ]
    )

    with pytest.raises(Exception):  # noqa: B017 - 异常类型由修复方定义
        router.account()


def test_same_currency_aggregation_still_sums_positive_control() -> None:
    """对照:同币种聚合必须照旧 —— 修复不能把多 venue 聚合本身干掉。"""
    router = BrokerRouter(
        [
            _CurrencyBroker("a", cash=60_000.0, currency="USD"),
            _CurrencyBroker("b", cash=40_000.0, currency="USD"),
        ]
    )

    acct = router.account()

    assert acct.equity == pytest.approx(100_000.0)
    assert acct.cash == pytest.approx(100_000.0)
    assert acct.currency == "USD"


def test_the_currency_broker_stub_really_reports_its_currency_positive_control() -> None:
    """对照:替身 broker 真的会报不同币种 —— 否则上面那条红只是替身写坏了。"""
    assert _CurrencyBroker("j", cash=1.0, currency="JPY").account().currency == "JPY"
