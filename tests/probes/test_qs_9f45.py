"""PaperOptionsBroker 反手时保留旧 `avg_price`,而这条新空头腿会去抵押品里计价(qs-9f45)。

`PaperOptionsBroker._upsert`(`src/quant/broker/paper_options.py:492-496`)是
`PaperBroker._upsert_position`(qs-7hjy)那个缺陷的**逐字拷贝**,连误导性的注释都一样:

    avg = (
        existing.avg_price  # shrinking keeps the entry price
        if existing.qty * qty_delta < 0
        else (existing.avg_price * existing.qty + fill_price * qty_delta) / new_qty
    )

注释写的是 shrinking(减仓),而减仓保留 `avg_price` 确实**对** —— 幸存腿的成本基础没变。
问题是 `existing.qty * qty_delta < 0` 这个条件对**反手**同样为真:多 +10 卖出 15 之后,
旧的多头腿已经被平掉、一条全新的空头腿按成交价开出,旧均价对它没有任何意义。

判据必须能分**三**格,不能只看符号 —— 一个「反号就贴成交价」的修法会让主张变绿,同时把
纯减仓那格弄坏:

| 情况 | 期望 `avg_price` |
|---|---|
| 同向加仓 | 加权平均 |
| 纯减仓 | 保留旧均价(幸存腿的成本基础没变) |
| 反手 | `fill_price`(旧腿已平,新腿按成交价开) |

区分点是 `abs(qty_delta) > abs(existing.qty)`,不是 `existing.qty * qty_delta < 0`。

## 为什么期权侧还多一层

`_margin_of`(:448)只累加 `pos.qty < 0` 的腿,取价时
`pos.market_price if pos.market_price is not None else pos.avg_price` —— **回落到
`avg_price`**。而反手正是「产生空头腿」的那个动作。所以一条带着旧多头入场价的空头腿,
在 mark 缺失时会被**按买入价**计抵押品,少留的押金经 `margin_used()` / `free_collateral()`
进 `_check_liquidation`,把强平线往外推。本文件把这一格也钉成断言,不只叙述。

**但这条回落分支今天够不着**(见 `test_e_...` 那条对照):`_upsert` 里
`mark = self._mark_price(symbol) or fill_price` 恒为 float,`submit` 又要求先有报价,
所以经成交路径反手出来的腿 `market_price` **必不为 None**,`_margin_of` 读的是 mark。
「反手把 avg_price 弄脏」与「market_price 是 None」这两个条件在今天的公开 API 上
**不共存**。`test_b_` 钉的是那条回落分支的契约(它是缺陷的放大器,修好之后即使 mark 缺失
也仍然算对),不是在声称今天已经少留了押金。

探针全程让**成交价 ≠ mark**:买按 ask 成交、卖按 bid 成交,而 `market_price` 是 mid。
一个错读 `market_price` 的探针会因此答错,不会「碰巧蒙对」(qs-ge8a 的教训)。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from quant.broker.paper_options import PaperOptionsBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType, Position

CALL = Symbol.parse("crypto.option.BTC-28MAR25-100000-C")
BEFORE = datetime(2025, 3, 1, tzinfo=UTC)

#: 指数固定,于是 settlement-ccy 价 = coin premium * 100_000(contract_size=1)。
_INDEX = 100_000.0

# 报价一:mid 0.0410 -> mark 4100;买成交在 ask 4200,卖成交在 bid 4000。
_BID_A, _ASK_A = 0.0400, 0.0420
_MARK_A, _BUY_A, _SELL_A = 4100.0, 4200.0, 4000.0
# 报价二:mid 0.0810 -> mark 8100;买成交在 ask 8200,卖成交在 bid 8000。
_BID_B, _ASK_B = 0.0800, 0.0820
_MARK_B, _BUY_B, _SELL_B = 8100.0, 8200.0, 8000.0

#: 现金给够,免得 `_fill_at` 的现金/保证金闸把成交挡掉——本探针量的不是那道闸。
_CASH = 10_000_000.0


def _broker() -> PaperOptionsBroker:
    return PaperOptionsBroker(initial_cash=_CASH, now=BEFORE)


def _quote(broker: PaperOptionsBroker, bid: float, ask: float) -> None:
    broker.set_quote(CALL, bid=bid, ask=ask, underlying=_INDEX)


def _trade(broker: PaperOptionsBroker, side: OrderSide, qty: float, tag: str) -> None:
    order = Order(client_id=tag, symbol=CALL, side=side, type=OrderType.MARKET, qty=qty)
    filled = broker.submit(order)
    assert filled.status.value == "filled", f"{tag} 没成交:{filled.status}"


def _long_10_at_quote_a() -> PaperOptionsBroker:
    """开一条 +10 的多头腿,成交价 4200(ask),mark 4100(mid)。"""
    broker = _broker()
    _quote(broker, _BID_A, _ASK_A)
    _trade(broker, OrderSide.BUY, 10.0, "open-long")
    return broker


def _only_position(broker: PaperOptionsBroker) -> Position:
    positions = broker.positions()
    assert len(positions) == 1, f"expected exactly one position, got {positions}"
    return positions[0]


@pytest.mark.xfail(
    strict=True,
    reason="qs-9f45: 反手被当成减仓,新腿带着旧的入场价(paper_options.py:492-496)",
)
def test_a_reversal_reprices_the_new_leg_at_the_fill() -> None:
    """核心契约:反手之后,持仓的 `avg_price` 就是开出这条新腿的那个成交价。

    两个方向都断言 —— 它们走的是同一个分支,一个坏另一个必然也坏。
    """
    # 多 -> 空:+10 @4200,卖 15 @8000 => -5 @8000
    long_to_short = _long_10_at_quote_a()
    _quote(long_to_short, _BID_B, _ASK_B)
    _trade(long_to_short, OrderSide.SELL, 15.0, "flip-to-short")
    flipped_short = _only_position(long_to_short)

    assert flipped_short.qty == pytest.approx(-5.0)
    assert flipped_short.avg_price == pytest.approx(_SELL_B), (
        f"反手后的空头腿每一张都是在 {_SELL_B} 卖出的,却带着 avg_price={flipped_short.avg_price}"
    )

    # 空 -> 多:-10 @4000,买 15 @8200 => +5 @8200
    short_to_long = _broker()
    _quote(short_to_long, _BID_A, _ASK_A)
    _trade(short_to_long, OrderSide.SELL, 10.0, "open-short")
    _quote(short_to_long, _BID_B, _ASK_B)
    _trade(short_to_long, OrderSide.BUY, 15.0, "flip-to-long")
    flipped_long = _only_position(short_to_long)

    assert flipped_long.qty == pytest.approx(5.0)
    assert flipped_long.avg_price == pytest.approx(_BUY_B), (
        f"反手后的多头腿每一张都是在 {_BUY_B} 买入的,却带着 avg_price={flipped_long.avg_price}"
    )


@pytest.mark.xfail(
    strict=True,
    reason="qs-9f45: mark 缺失时 _margin_of 回落到 avg_price,反手腿于是按旧多头买入价计押金",
)
def test_b_a_reversed_short_is_collateralized_at_the_new_legs_price() -> None:
    """缺陷的**后果**那一格:抵押品不许按一个已经平掉的多头腿的入场价来算。

    `_margin_of` 的公式(`pct * notional + mark liability`)本票不动;这里量的是**喂给它
    的价**。把 mark 抹掉,逼它走文档写明的 `avg_price` 回落分支:

    - 反手后正确的 `avg_price` = 8000 -> 0.15 * 500_000 + 5 * 8000 = **115_000**
    - 缺陷下的 `avg_price` = 4200 -> 0.15 * 500_000 + 5 * 4200 = **96_000**(少留 19_000)

    这条回落分支在今天的成交路径上够不着(`test_e_` 是那条对照),所以它钉的是
    「即使 mark 缺失也仍然算对」的契约 —— 修好之后 avg_price 就是新腿的成交价,
    两条取价路径于是给出同一个数量级的押金,回落不再是个放大器。
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.SELL, 15.0, "flip-to-short")

    # 抹掉 mark,强制 _margin_of 走 `else pos.avg_price` 那一支。
    broker._positions = {
        key: pos.model_copy(update={"market_price": None}) for key, pos in broker._positions.items()
    }

    notional = 5.0 * _INDEX  # contract_size=1
    expected = broker.short_margin_pct * notional + 5.0 * _SELL_B
    under_the_bug = broker.short_margin_pct * notional + 5.0 * _BUY_A
    assert under_the_bug < expected  # 缺陷的方向:少留,不是多留

    assert broker.margin_used() == pytest.approx(expected), (
        f"反手出来的空头腿要按它自己的成交价 {_SELL_B} 计抵押品;"
        f"按旧多头入场价 {_BUY_A} 算会少留 {expected - under_the_bug:.0f}"
    )


def test_c_a_pure_reduction_keeps_the_surviving_legs_cost_positive_control() -> None:
    """阳性对照一(**今天是绿的,必须保持绿**):纯减仓保留旧均价。

    这条是针对**假修复**的:把 `existing.qty * qty_delta < 0` 那一支整个改成
    `avg = fill_price` 会让上面两条主张立刻变绿,同时把这一格弄坏 —— 幸存的 +7 张的成本
    基础并没有因为卖掉 3 张而变成 8000。没有这条对照,「主张绿了」不等于「修对了」。
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.SELL, 3.0, "shrink")
    position = _only_position(broker)

    assert position.qty == pytest.approx(7.0)
    assert position.avg_price == pytest.approx(_BUY_A), (
        "减仓不改变幸存腿的成本基础;这一格在 qs-9f45 之前就是对的,修反手不许把它弄坏"
    )


def test_d_adding_to_a_leg_still_weight_averages_positive_control() -> None:
    """阳性对照二(**今天是绿的,必须保持绿**):同向加仓仍是加权平均。

    针对更粗暴的假修复:干脆删掉分支、一律 `avg = fill_price`。那样上面的主张也会绿,
    而这一格会从 6200 变成 8200。
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.BUY, 10.0, "add")
    position = _only_position(broker)

    expected = (_BUY_A * 10.0 + _BUY_B * 10.0) / 20.0  # 6200
    assert position.qty == pytest.approx(20.0)
    assert position.avg_price == pytest.approx(expected)


def test_e_todays_fill_path_always_stamps_a_mark_positive_control() -> None:
    """阳性对照三(**够得着的那条**):今天成交路径上的押金是 mark 驱动的,没被弄脏。

    这同时是本票的**影响面收据**:`_upsert` 里 `mark = self._mark_price(symbol) or
    fill_price` 恒为 float,所以反手出来的腿 `market_price` 必不为 None,`_margin_of`
    读的是 mark 8100 而不是 `avg_price`。于是:

    - `margin_used()` = 0.15 * 500_000 + 5 * 8100 = 115_500,**修复前后同值**;
    - 已记录的押金/权益数字不会因为本票改变(变的只有 `avg_price` 与 `unrealized_pnl`)。

    它也是一道守卫:哪天有人让 `_upsert` 不再盖 mark,这条会连同 `test_b_` 一起响。
    """
    broker = _long_10_at_quote_a()
    _quote(broker, _BID_B, _ASK_B)
    _trade(broker, OrderSide.SELL, 15.0, "flip-to-short")
    position = _only_position(broker)

    assert position.market_price is not None, "成交路径必须盖 mark,否则回落分支就活了"
    assert position.market_price == pytest.approx(_MARK_B)
    assert broker.margin_used() == pytest.approx(
        broker.short_margin_pct * 5.0 * _INDEX + 5.0 * _MARK_B
    )


def test_f_the_probe_reads_avg_price_not_the_mark_positive_control() -> None:
    """阳性对照四(**可区分性**):探针读的确实是 `avg_price`,而且它与 mark 可区分。

    刚开仓时 `avg_price` 必须是**成交价** 4200(ask),不是 `market_price` 4100(mid)。
    一个错读 `market_price` 的探针会在这里失败 —— 这就是「给它一个已知答案,它答不答得对」。
    顺带钉住:反手那条主张断言的 8000 也确实不等于当时的 mark 8100,所以它不可能被
    「碰巧读到 mark」蒙对。
    """
    broker = _long_10_at_quote_a()
    position = _only_position(broker)

    assert position.market_price == pytest.approx(_MARK_A)
    assert position.avg_price == pytest.approx(_BUY_A)
    assert position.avg_price != pytest.approx(position.market_price)
    assert abs(_SELL_B - _MARK_B) > 1.0


def test_g_the_resident_keeper_says_a_flip_reprices_at_the_fill_positive_control() -> None:
    """阳性对照五(**期望不是我编的**):本仓自己的 keeper 对这三格的判决。

    `PositionState.apply`(qs-lve.14 的常驻持仓 keeper)是 reconcile 拿来和 venue 对账的
    那一份语义。同一串成交喂给它:反手 -> `avg_cost = fill.price`,纯减仓 -> 保留旧均价。
    所以上面要求 `PaperOptionsBroker` 做的事,正是本仓已经写下、并且已经在用来判 break 的
    语义 —— 这条对照同时证明「反手 avg == fill」这个断言形状是**可满足的**,不是一个永远
    答不对的探测器。qs-7hjy 已按同一判据修好了 `PaperBroker`,本票是同一条规则的另一半。
    """
    from quant.execution.positions import PositionFill, PositionState

    def _fill(side: OrderSide, qty: float, price: float) -> PositionFill:
        return PositionFill(
            fill_id=f"{side}-{qty}@{price}", symbol=CALL, side=side, qty=qty, price=price
        )

    flipped = PositionState(symbol=CALL, currency="USD")
    flipped.apply(_fill(OrderSide.BUY, 10.0, _BUY_A))
    assert flipped.avg_cost == pytest.approx(_BUY_A)
    flipped.apply(_fill(OrderSide.SELL, 15.0, _SELL_B))
    assert flipped.qty == pytest.approx(-5.0)
    assert flipped.avg_cost == pytest.approx(_SELL_B), "keeper: 反手按成交价重开新腿"

    shrunk = PositionState(symbol=CALL, currency="USD")
    shrunk.apply(_fill(OrderSide.BUY, 10.0, _BUY_A))
    shrunk.apply(_fill(OrderSide.SELL, 3.0, _SELL_B))
    assert shrunk.qty == pytest.approx(7.0)
    assert shrunk.avg_cost == pytest.approx(_BUY_A), "keeper: 减仓保留幸存腿的成本基础"
