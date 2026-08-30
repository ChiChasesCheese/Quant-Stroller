"""生产 book 路径的盘前网关,比自称 NON-PROD demo 的那条更不设防(qs-t435)。

`RiskManager` 有八个控制,构造函数里**六个**默认是关的(`None` / 空集合):price band、
下单频率、单标的仓位、单笔名义上限、日内回撤熔断、黑名单。只有 `max_position_pct` 与
`max_gross_exposure` 默认开。

关键不在「有默认值」,而在**谁用了哪些**:

* `flow_risk_manager()` —— 已退役的 NON-PROD SMA demo(qs-6yyk.5)曾经唯一的调用方;
  设了四个控制,现在只作为本探针的参照基线留着(不再接在任何交易路径上);
* `book_engine` —— 注释指明它是 "production weight-reconcile seam" 的驱动 ——
  和 `papertrack.track._replay` 一样,只传两个,其余六个静默关闭。

于是**已下线的 demo 比在跑的 book 更安全**。这不是"默认值保守与否"的口味问题,而是保护
强度与路径重要性成反比。

探针取的是 `book_engine` **真实返回的那个 engine 上挂的 risk 对象**,不是照抄那两行构造
—— 照抄出来的断言只会重述代码,而这里要问的是「它放行了什么」。

**已修复(2026-08-02)**:三个下单路径收进 `execution.risk.pretrade_gateway` 这一个构造点,
缺省值从 `BookSpec` 派生。xfail 标记随之摘除 —— 探针不随票关闭而消失,它从此在 CI 里
永久守着这条回归。下面第五条(裸构造仍然六个默认关)刻意保留:根因还在构造函数里,
真要根治得让那六个控制**必须显式声明**,那是比接线更大的一次改动。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType
from quant.execution.risk import RiskManager
from quant.papertrack import BookSpec, Schedule
from quant.scheduler.flows.daily import book_engine, flow_risk_manager

_MARK = 100.0
_SYMBOL = "us.stock.AAA"


def _weights(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str) -> dict[str, float]:
    return {"AAA": 0.50}


def _spec() -> BookSpec:
    return BookSpec(
        name="probe_qs_t435",
        market="us.stock",
        universe=("AAA",),
        target_weights=_weights,
        schedule=Schedule.daily(),
        initial_cash=100_000.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )


def _fat_finger() -> Order:
    """一笔限价打在 mark 的 5 倍上 —— 典型的「多按了一个零」。

    数量刻意很小,好让它过得了仓位/敞口两道**开着的**闸:这样若它仍被放行,原因只能是
    price band 那道**关着的**闸,而不是别的什么。
    """
    return Order(
        client_id="probe_qs_t435_fat",
        symbol=Symbol.parse(_SYMBOL),
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=_MARK * 5.0,
    )


def _account() -> Account:
    return Account(cash=100_000.0, equity=100_000.0, positions=[])


def _production_gateway() -> RiskManager:
    engine, _broker, _router = book_engine(_spec())
    return engine.risk


def test_the_production_book_gateway_refuses_a_fat_finger_limit() -> None:
    """核心契约:在跑的 book 路径至少要挡住 demo 路径挡得住的东西。"""
    check = _production_gateway().check(_fat_finger(), _account(), _MARK, now=datetime.now(UTC))

    assert check.ok is False


def test_the_production_gateway_is_no_weaker_than_the_non_prod_demo_one() -> None:
    """把不变量写成不变量,而不是逐个数字段:**保护强度不该与路径重要性成反比**。

    只钉「price band 有没有设」会让另外五个控制继续静默地缺席;这一条一旦有人补上一个
    控制就会自动收紧,不需要回来改测试。
    """
    prod, demo = _production_gateway(), flow_risk_manager()

    weaker = [
        name
        for name in ("price_band_pct", "max_orders_per_window", "max_symbol_position_pct")
        if getattr(demo, name) is not None and getattr(prod, name) is None
    ]

    assert not weaker, f"生产网关缺了 demo 路径已有的控制:{weaker}"


def test_the_demo_gateway_does_refuse_it_positive_control() -> None:
    """阳性对照:同一笔单在 demo 网关上**确实**被拒。

    没有这一条,上面那条红可能只是因为这笔单根本不是胖手指(比如 `check` 压根不看
    `limit_price`),探针就一直在量别的东西 —— qs-ge8a 的教训。
    """
    check = flow_risk_manager().check(_fat_finger(), _account(), _MARK, now=datetime.now(UTC))

    assert check.ok is False
    assert "price band" in check.reason


def test_the_gateway_still_passes_a_sane_order_positive_control() -> None:
    """第二个阳性对照:demo 网关不是「什么都拒」—— 否则上一条毫无信息量。"""
    sane = Order(
        client_id="probe_qs_t435_sane",
        symbol=Symbol.parse(_SYMBOL),
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=_MARK * 1.01,
    )

    assert flow_risk_manager().check(sane, _account(), _MARK, now=datetime.now(UTC)).ok is True


def test_a_bare_risk_manager_silently_leaves_six_controls_off_positive_control() -> None:
    """第三个阳性对照,钉住**根因**:什么都不说就能造出一个六个控制全关的网关。

    接线已经修好(三条路径都走 `pretrade_gateway`),但**根因仍在**:直接
    `RiskManager()` 依然能造出一个六个控制全关的网关。真要根治得让那六个控制必须显式声明,
    那会改动全仓 90+ 个构造点。这条因此留着记录现状 —— 哪天根因被消灭,它会变红,
    那正是该回来一起删掉它的信号。
    """
    bare = RiskManager()

    off = [
        n
        for n in (
            "price_band_pct",
            "max_orders_per_window",
            "max_symbol_position_pct",
            "max_order_notional",
            "max_intraday_drawdown_pct",
        )
        if getattr(bare, n) is None
    ]

    assert len(off) == 5 and not bare.blacklist  # 五个 None + 空黑名单 = 六个默认关
