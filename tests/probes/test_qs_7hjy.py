"""PaperBroker 反手时保留旧 `avg_price`,给新腿贴上一个 venue 从没报过的价(qs-7hjy)。

`PaperBroker._upsert_position`(`src/quant/broker/paper.py:314-315`)只用**符号**区分分支:

    if existing.qty * qty_delta < 0:
        avg = existing.avg_price  # shrinking

注释写的是 shrinking(减仓),而减仓时保留 `avg_price` 确实**对** —— 幸存的那条腿的成本
基础没变。问题是这个条件对**反手**同样为真:多 +100 卖出 150 之后,旧的多头腿已经被平掉、
一条全新的空头腿按成交价开出,旧均价对它没有任何意义。于是空头 -50 带着 `avg_price=10.1`
走下去,而它的每一股都是在 19.8 成交的。

本仓自己的常驻持仓 keeper(`quant.execution.positions.PositionState.apply`)对同一件事的
判决是 "flipped past flat → `avg_cost = fill.price`" —— 所以这不是两种可接受的约定之争,
是 PaperBroker 与本仓已写下的语义**不一致**,任何经 PaperBroker 的反手都会被 reconcile
判成 price break。

判据必须能分**三**格,不能只看符号 —— 一个「反号就贴成交价」的修法会让下面的主张变绿,
同时把纯减仓那格弄坏:

| 情况 | 期望 `avg_price` |
|---|---|
| 同向加仓 | 加权平均 |
| 纯减仓 | 保留旧均价(幸存腿的成本基础没变) |
| 反手 | `fill_price`(旧腿已平,新腿按成交价开) |

区分点是 `abs(qty_delta) > abs(existing.qty)`,不是 `existing.qty * qty_delta < 0`。

探针全程用 **`slippage_bps=100`**,于是成交价 ≠ mark(买 10→10.1,卖 20→19.8)。这是
刻意的:如果成交价恰好等于 mark,一个错读 `market_price` 的探针也会「答对」,那它就一直
在量别的东西(qs-ge8a 的教训)。
"""

from __future__ import annotations

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide

SYM = Symbol.parse("us.stock.AAPL")

# slippage_bps=100 -> 1% -> 买贵 1%,卖便宜 1%;成交价与 mark 必然不同。
_SLIP_BPS = 100.0
_BUY_AT_10 = 10.0 * 1.01  # 10.1
_SELL_AT_20 = 20.0 * 0.99  # 19.8
_BUY_AT_20 = 20.0 * 1.01  # 20.2
_BUY_AT_5 = 5.0 * 1.01  # 5.05


def _broker() -> PaperBroker:
    return PaperBroker(initial_cash=1_000_000.0, slippage_bps=_SLIP_BPS)


def _long_100_at_10() -> PaperBroker:
    """开一条 +100 的多头腿,成交价 10.1(mark 10 + 1% 滑点)。"""
    broker = _broker()
    broker.set_mark(SYM, 10.0)
    broker.market_buy(SYM, 100.0, "open-long")
    return broker


def _only_position(broker: PaperBroker) -> object:
    positions = broker.positions()
    assert len(positions) == 1, f"expected exactly one position, got {positions}"
    return positions[0]


@pytest.mark.xfail(
    strict=True,
    reason="qs-7hjy: PaperBroker 反手保留旧 avg_price,新腿带着 venue 从没给过的价格",
)
def test_a_reversal_reprices_the_new_leg_at_the_fill() -> None:
    """核心契约:反手之后,持仓的 `avg_price` 就是开出这条新腿的那个成交价。

    两个方向都断言 —— 它们走的是同一个分支,一个坏另一个必然也坏。
    """
    # 多 -> 空:+100 @10.1,卖 150 @19.8 => -50 @19.8
    long_to_short = _long_100_at_10()
    long_to_short.set_mark(SYM, 20.0)
    long_to_short.market_sell(SYM, 150.0, "flip-to-short")
    flipped_short = _only_position(long_to_short)

    assert flipped_short.qty == pytest.approx(-50.0)
    assert flipped_short.avg_price == pytest.approx(_SELL_AT_20), (
        f"反手后的空头腿每一股都是在 {_SELL_AT_20} 成交的,"
        f"却带着 avg_price={flipped_short.avg_price}"
    )

    # 空 -> 多:-100 @9.9,买 250 @5.05 => +150 @5.05
    short_to_long = _broker()
    short_to_long.set_mark(SYM, 10.0)
    short_to_long.market_sell(SYM, 100.0, "open-short")
    short_to_long.set_mark(SYM, 5.0)
    short_to_long.market_buy(SYM, 250.0, "flip-to-long")
    flipped_long = _only_position(short_to_long)

    assert flipped_long.qty == pytest.approx(150.0)
    assert flipped_long.avg_price == pytest.approx(_BUY_AT_5), (
        f"反手后的多头腿每一股都是在 {_BUY_AT_5} 成交的,却带着 avg_price={flipped_long.avg_price}"
    )


def test_a_pure_reduction_keeps_the_surviving_legs_cost_positive_control() -> None:
    """阳性对照一(**今天是绿的,必须保持绿**):纯减仓保留旧均价。

    这条是针对**假修复**的:把 `existing.qty * qty_delta < 0` 整个分支改成
    `avg = fill_price` 会让上面那条主张立刻变绿,同时把这一格弄坏 —— 幸存的 +70 的成本
    基础并没有因为卖掉 30 股而变成 19.8。没有这条对照,「主张绿了」不等于「修对了」。
    """
    broker = _long_100_at_10()
    broker.set_mark(SYM, 20.0)
    broker.market_sell(SYM, 30.0, "shrink")
    position = _only_position(broker)

    assert position.qty == pytest.approx(70.0)
    assert position.avg_price == pytest.approx(_BUY_AT_10), (
        "减仓不改变幸存腿的成本基础;这一格在 qs-7hjy 之前就是对的,修反手不许把它弄坏"
    )


def test_adding_to_a_leg_still_weight_averages_positive_control() -> None:
    """阳性对照二(**今天是绿的,必须保持绿**):同向加仓仍是加权平均。

    针对更粗暴的假修复:干脆删掉分支、一律 `avg = fill_price`。那样上面的主张也会绿,
    而这一格会从 15.15 变成 20.2。
    """
    broker = _long_100_at_10()
    broker.set_mark(SYM, 20.0)
    broker.market_buy(SYM, 100.0, "add")
    position = _only_position(broker)

    expected = (_BUY_AT_10 * 100.0 + _BUY_AT_20 * 100.0) / 200.0  # 15.15
    assert position.qty == pytest.approx(200.0)
    assert position.avg_price == pytest.approx(expected)


def test_the_probe_reads_avg_price_not_the_mark_positive_control() -> None:
    """阳性对照三(**够得着**):探针读的确实是 `avg_price`,而且它与 mark 可区分。

    刚开仓时 `avg_price` 必须是**成交价** 10.1,不是 `market_price` 10.0。一个错读
    `market_price` 的探针会在这里失败 —— 这就是「给它一个已知答案,它答不答得对」。
    顺带钉住:反手那条主张断言的 19.8 也确实不等于当时的 mark 20.0,所以它不可能被
    「碰巧读到 mark」蒙对。
    """
    broker = _long_100_at_10()
    position = _only_position(broker)

    assert position.market_price == pytest.approx(10.0)
    assert position.avg_price == pytest.approx(_BUY_AT_10)
    assert position.avg_price != pytest.approx(position.market_price)
    assert abs(_SELL_AT_20 - 20.0) > 0.1


def test_the_resident_keeper_says_a_flip_reprices_at_the_fill_positive_control() -> None:
    """阳性对照四(**期望不是我编的**):本仓自己的 keeper 对这三格的判决。

    `PositionState.apply` 是 qs-lve.14 的常驻持仓 keeper,reconcile 拿它和 venue 对账。
    同一串成交喂给它:反手 -> `avg_cost = fill.price`,纯减仓 -> 保留旧均价。所以上面
    要求 PaperBroker 做的事,正是本仓已经写下、并且已经在用来判 break 的语义 —— 这条
    对照同时证明「反手 avg == fill」这个断言形状是**可满足的**,不是一个永远答不对的探测器。
    """
    from quant.execution.positions import PositionFill, PositionState

    def _fill(side: OrderSide, qty: float, price: float) -> PositionFill:
        return PositionFill(
            fill_id=f"{side}-{qty}@{price}", symbol=SYM, side=side, qty=qty, price=price
        )

    flipped = PositionState(symbol=SYM, currency="USD")
    flipped.apply(_fill(OrderSide.BUY, 100.0, _BUY_AT_10))
    assert flipped.avg_cost == pytest.approx(_BUY_AT_10)
    flipped.apply(_fill(OrderSide.SELL, 150.0, _SELL_AT_20))
    assert flipped.qty == pytest.approx(-50.0)
    assert flipped.avg_cost == pytest.approx(_SELL_AT_20), "keeper: 反手按成交价重开新腿"

    shrunk = PositionState(symbol=SYM, currency="USD")
    shrunk.apply(_fill(OrderSide.BUY, 100.0, _BUY_AT_10))
    shrunk.apply(_fill(OrderSide.SELL, 30.0, _SELL_AT_20))
    assert shrunk.qty == pytest.approx(70.0)
    assert shrunk.avg_cost == pytest.approx(_BUY_AT_10), "keeper: 减仓保留幸存腿的成本基础"
