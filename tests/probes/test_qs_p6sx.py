"""生产写入路径可以让一张已成交的订单退回未成交(qs-p6sx)。

立票时(main @ e1677319)仓里有两套订单持久化,而**只有没人用的那一套**是单调的:

* ``TradeDB.record_submit`` 按 ``client_id`` 写 ``order_lifecycle``,带 rank 守卫 ——
  终态冻结、``filled_qty`` 只增、乱序消息被忽略。19 条测试钉着它。生产调用者:**0 个**。
* ``TradeDB.record`` 按 ``order_id`` 写 ``orders``/``fills``,而它的
  ``ON CONFLICT(order_id) DO UPDATE SET status=excluded.status`` **无条件覆盖**。
  生产调用者:``scheduler/flows/daily.py:1044``(book 换仓)、
  ``execution/heartbeat.py:51``(心跳循环)、``execution/router.py:205``(kill sweep)。

于是 CONTEXT.md「order lifecycle」那条 _Avoid_ ——「让延迟到达的 OPEN 把 FILLED 退回未成交」
—— 在唯一真正跑着的那条路径上原样成立。

**范围要说准:这是潜伏缺陷,不是正在发生的生产回归。** 今天没有任何生产路径会对同一个
``order_id`` 调两次 ``record()`` —— daily/heartbeat 每个 tick 记的是当 tick 新建的单。缺陷要
打响,需要的正是这本账**存在的理由**那几条路径:崩溃重放、boot-reconcile 对账、以及任何将来
回写 venue 状态更新的轮询循环。所以判据是「账本必须不可被倒退」,不是「已经被倒退过」——
而这本账被写下来就是为了在崩溃之后被信任。后果也不止记账难看:``open_orders`` 靠 status 判
在途集,一张被退回 OPEN 的已成交单会被 boot-reconcile 当成还挂在场上的活单。

探针不碰 venue:直接把两条 venue 消息(先 FILLED,后迟到的 OPEN)按顺序喂给生产写入口,
问它持久化下来的是哪一个。

**已修复**:守卫下沉到 ``record()`` 自己(``_monotonic_merge``,与 ``record_submit``
同一个函数),三个调用点不动 —— 「乱序 venue 消息不能倒退持久化状态」是这本账的不变量,
不是每个调用者要记得的礼节。xfail 已摘,下面几条现在都是常绿的回归守卫。
"""

from __future__ import annotations

from pathlib import Path

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")

#: 两条消息说的是**同一张单**——venue id 是 ``record`` 的幂等键,client_id 是
#: ``record_submit`` 的。两个键都固定,所以两条路径看到的是同一个序列。
_ORDER_ID = "ord-1"
_CLIENT_ID = "live-us.stock.AAPL-1"


def _venue_msg(status: OrderStatus, *, filled: float, price: float | None) -> Order:
    return Order(
        id=_ORDER_ID,
        client_id=_CLIENT_ID,
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=status,
        filled_qty=filled,
        avg_fill_price=price,
    )


def _filled_msg() -> Order:
    return _venue_msg(OrderStatus.FILLED, filled=10.0, price=100.0)


def _late_open_msg() -> Order:
    """同一张单的 ``open`` 消息,在 ``filled`` **之后**才送到(重连补发/乱序)。"""
    return _venue_msg(OrderStatus.OPEN, filled=0.0, price=None)


def test_a_late_open_does_not_un_fill_the_orders_journal(tmp_path: Path) -> None:
    """核心契约:没有任何一条持久化路径能让订单状态倒退——包括生产实际走的那条。"""
    db = TradeDB(tmp_path / "trades.db")

    db.record(_filled_msg())
    db.record(_late_open_msg())

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0
    assert persisted.avg_fill_price == 100.0


def test_a_rejected_message_does_not_donate_its_price_either(tmp_path: Path) -> None:
    """守住状态却收下陈旧价格,比原缺陷更能骗过 TCA。

    迟到的 ``PARTIAL 5@99`` 被守卫判负之后,它的 99 也必须一起被丢掉 —— 否则留下的是
    一行内部自洽(filled/10)但成交价错的记录,而自洽的行读起来像一笔真实执行。
    """
    db = TradeDB(tmp_path / "trades.db")

    db.record(_filled_msg())
    db.record(_venue_msg(OrderStatus.PARTIAL, filled=5.0, price=99.0))

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0
    assert persisted.avg_fill_price == 100.0  # 不是 99.0


def test_the_lifecycle_journal_refuses_the_same_sequence_positive_control(tmp_path: Path) -> None:
    """阳性对照一:这个序列**确实**是一次倒退,而单调守卫**确实**认得它。

    同样两条消息走 ``record_submit`` —— 守卫在,FILLED 留住。没有这一条,上面那条红
    也可能只是因为我构造的序列根本不是倒退(qs-ge8a 的教训)。
    """
    db = TradeDB(tmp_path / "trades.db")

    db.record_submit(_filled_msg())
    db.record_submit(_late_open_msg())

    assert db.status_of(_CLIENT_ID) == OrderStatus.FILLED


def test_record_still_advances_a_forward_transition_positive_control(tmp_path: Path) -> None:
    """阳性对照二,钉住**另一侧**:守卫不是「不再更新 status」。

    一道把所有更新都冻掉的闸同样能让上面那条转绿,而那会让 ``orders`` 表永远停在第一条
    消息上。正向推进必须照常落库。
    """
    db = TradeDB(tmp_path / "trades.db")

    db.record(_venue_msg(OrderStatus.OPEN, filled=0.0, price=None))
    db.record(_filled_msg())

    (persisted,) = db.orders()
    assert persisted.status == OrderStatus.FILLED
    assert persisted.filled_qty == 10.0


def test_the_live_heartbeat_journals_through_record_positive_control(tmp_path: Path) -> None:
    """阳性对照三,钉住**位置**:``orders`` 表里的行正是 ``record`` 在生产路径上写的。

    没有这一条,上面的主张可能是在指控一个没人调用的方法。这里跑真的
    ``LiveHeartbeat.run_once``(PaperBroker,离线),它落库的那一行就是被上面那条
    ``ON CONFLICT`` 覆盖的那一行。
    """
    from quant.broker.paper import PaperBroker
    from quant.execution.boot_reconcile import BootClearance
    from quant.execution.engine import LiveEngine
    from quant.execution.heartbeat import LiveHeartbeat
    from quant.execution.risk import RiskManager
    from quant.execution.router import BrokerRouter

    db = TradeDB(tmp_path / "trades.db")
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("hermetic probe: in-process PaperBroker"),
    )

    result = LiveHeartbeat(engine, db).run_once({AAPL: 100.0}, {AAPL: 0.10})

    (submitted,) = result.submitted
    assert [o.id for o in db.orders()] == [submitted.id]
