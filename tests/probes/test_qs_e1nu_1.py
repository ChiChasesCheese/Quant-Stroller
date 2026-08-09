"""生产装配路径构造 LiveEngine 时,从不问 venue 它手上有什么(qs-e1nu.1)。

文件名注:票号是 ``qs-e1nu.1``,``quant.probes.probe_path`` 的机械命名会得到
``test_qs_e1nu.1.py`` —— 一个带点号的模块名 pytest 无法 import。这里按仓内约定把
分隔符统一成下划线(``test_qs_e1nu_1.py``);该票 type=task,不受
``test_every_bug_claim_has_a_probe`` 的 bug 闸管辖,命名分歧无副作用。

主张(立票时 main @ fa9d6a20 复核):

* ``execution/boot_reconcile.require_aligned_boot`` —— 重启后发第一单前拉 venue 真实
  持仓/挂单与本地 ``TradeDB`` 对账、漂移即 HALT 的那道闸 —— **生产调用者 0 个**。
  仅 ``tests/execution/test_boot_reconcile.py`` 与 ``test_live_dry_run_e2e.py`` 手工调它。
* ``LiveEngine`` 没有任何 boot gate:``tick()`` 第一行就开始推 marks、算目标、提交订单。
  一个"从没问过 venue"的引擎和一个"刚对完账"的引擎在类型上完全无法区分。

后果不是记账难看:进程崩溃重启后,本地 ``TradeDB`` 认为在途的单可能早已成交,venue 上
还挂着我们不认识的孤儿单。在这两种分歧之上继续 reconcile 目标权重,正是一次重启把仓位
做成两倍、或者和一次人工干预对打的方式。

修法(spec §阶段1):``BootClearance`` frozen dataclass **只能由 require_aligned_boot()
铸造**,``LiveEngine`` 把它设成无默认值的必填字段 —— "未对账"从此不是一个能构造出来的状态。

**已修复**:``clearance`` 已是 ``LiveEngine`` 的 kw-only 必填字段;
``_run_book_path``(持久化 book 路径)过真闸,纯模拟驱动用具名豁免
``BootClearance.for_simulated_venue()``。xfail 已摘,下面两条是常绿回归守卫。
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.execution import boot_reconcile
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.papertrack import BookSpec, Schedule

AAA = Symbol.parse("us.stock.AAA")


def _spec() -> BookSpec:
    return BookSpec(  # type: ignore[arg-type]
        name="qs_e1nu_1_probe",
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


class _GateCounter:
    """统计 ``require_aligned_boot`` 被调用了几次 —— 换掉**每一个**已经绑定了这个名字的
    模块属性,而不只是定义它的那个。``from ... import require_aligned_boot`` 会在调用方
    模块上留一份独立引用,只打 patch 到 ``boot_reconcile`` 上会漏掉它,让探针在闸其实被
    调用时仍然报 0 —— 一个恒红的探针和一个不响的探针一样没用。"""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def _wrap(self, real: Any) -> Any:
        def counting(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(args)
            return real(*args, **kwargs)

        return counting

    def bound_modules(self) -> list[ModuleType]:
        return [
            mod
            for name, mod in list(sys.modules.items())
            if name.startswith("quant.") and getattr(mod, "require_aligned_boot", None) is not None
        ]


@pytest.fixture
def gate_counter(monkeypatch: pytest.MonkeyPatch) -> Iterator[_GateCounter]:
    counter = _GateCounter()
    real = getattr(boot_reconcile, "require_aligned_boot", None)
    if real is not None:
        for mod in counter.bound_modules():
            monkeypatch.setattr(mod, "require_aligned_boot", counter._wrap(real))
    yield counter


def _run_persisted_book_tick(tmp_path: Path) -> Any:
    """生产 book 路径的一次 tick —— 显式 marks/weights 让它完全离线(不碰 DuckDB/网络),
    但装配、风控、LiveEngine.tick、TradeDB 落库全都是生产那一份代码。"""
    from quant.scheduler.flows.daily import _run_book_path

    return _run_book_path(
        _spec(),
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


# --------------------------------------------------------------- 主张


def test_the_persisted_book_path_asks_the_venue_before_its_first_order(
    tmp_path: Path, gate_counter: _GateCounter
) -> None:
    """生产装配路径必须经过一次 ``require_aligned_boot``。

    量的是"这条路径跑完,那道闸被调用过几次",不是"某个函数存在"。"""
    _run_persisted_book_tick(tmp_path)

    assert gate_counter.calls, (
        "qs-e1nu.1: 持久化 book 路径跑完一次 tick,require_aligned_boot 一次都没被调用 —— "
        "重启后的第一单不问 venue 手上有什么"
    )


def test_live_engine_is_unconstructible_without_a_boot_clearance() -> None:
    """ "未对账"必须是一个**构造不出来**的状态,而不是一条要靠评审抓的规矩。"""
    router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])

    with pytest.raises(TypeError):
        LiveEngine(router, RiskManager())  # type: ignore[call-arg]


# --------------------------------------------------------------- 阳性对照


def test_the_gate_counter_sees_a_direct_call_positive_control(
    tmp_path: Path, gate_counter: _GateCounter
) -> None:
    """对照一:探测器**真的会响**。

    走和上面同一个被 patch 的名字直接调一次闸;计数器必须记到 1。没有这一条,上面那条
    红可能只是因为我 patch 错了模块(``from ... import`` 的第二份引用),而不是因为闸
    真的没人调 —— 一个永远报 0 的计数器看起来和一个诚实的红一模一样。

    闸本身抛不抛在这里无所谓,也**必须**无所谓:立票时它的签名收单个 broker,修好后收
    ``BrokerRouter``,而这条对照量的只是"包装器有没有看见这次调用"。闸的行为由
    ``tests/execution/test_boot_reconcile.py`` 钉。
    """
    import contextlib

    from quant.execution.trade_db import TradeDB

    gate = getattr(boot_reconcile, "require_aligned_boot", None)
    if gate is None:  # pragma: no cover - 闸消失了,主张本身失效
        pytest.fail("require_aligned_boot 不存在了 —— 探针在指控一个不存在的缝")

    router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])
    with contextlib.suppress(Exception):
        gate(router, TradeDB(tmp_path / "probe.db"))

    assert len(gate_counter.calls) == 1


def test_the_persisted_book_path_really_assembles_and_ticks_an_engine_positive_control(
    tmp_path: Path,
) -> None:
    """对照二,钉住**位置**:上面那条驱动的确实是一条会装配 LiveEngine 并发单的路径。

    如果 ``_run_book_path`` 在这些入参下提前 return(warm-up / 空 panel),"闸没被调用"
    就成了同义反复 —— 一条从来没有能力答对的探针(qs-ge8a 的教训)。这里要求它真的
    提交了订单,而生产里提交订单的唯一出口就是 ``LiveEngine.tick``。
    """
    result = _run_persisted_book_tick(tmp_path)

    assert result.ok
    assert result.n_output >= 1, "这条路径没发出任何订单 —— 它没走到 LiveEngine.tick"


def test_a_missing_required_field_really_raises_typeerror_positive_control() -> None:
    """对照三:"少给一个必填字段就 ``TypeError``" 这个探测方式本身是有效的。

    ``risk`` 今天已经是必填,漏掉它必须炸 —— 证明上面那条主张失败时,失败的原因是
    ``clearance`` 可以不给,而不是 dataclass 根本不会因为缺字段报错。
    """
    router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])

    with pytest.raises(TypeError):
        LiveEngine(router)  # type: ignore[call-arg]
