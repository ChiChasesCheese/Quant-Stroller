"""fill 日志必须能读回它自己写出去的东西(qs-eqnr)。

`arrival_price is None` 是**只在实盘出现**的值:引擎在场馆不戳到达价时刻意保留 None
(`engine.py:409`,注释写着 "Do NOT fall back to decision_price"),而只有 `PaperBroker` /
`PaperOptionsBroker` 会戳 —— `CCXTBroker` 和 `AlpacaBroker` 从不。

编码端把它写成 JSON `null`(正确);解码端做 `float(row["arrival_price"])`,
而 `load_fills` 的 guard 只捕 `(JSONDecodeError, KeyError, ValueError)` —— `float(None)` 抛的是
**`TypeError`**。`fills.jsonl` 是 append-only 且无修复路径,`daily_flow` 又无条件调 `load_fills`
⇒ **一笔实盘成交写进去,此后每次 daily flow 都崩,不可逆。**

领域层本来就是对的:`FillTCA.arrival_price` 标注为 `float | None`,并且
`arrival_known` / `delay_bps` / `trading_bps` / `is_bps` 四个属性**全部**显式处理了 None。
只有解码端违反了它自己的类型。

根因比这个 bug 更值得记:**唯一的 broker fake 是 `PaperBroker`,而它拥有真实 adapter
没有的能力**(`set_mark` / `charge_fee` / 瞬时 arrival 戳)。所以"只在实盘出现的形状"
从来没被任何测试触达 —— 本文件因此显式构造那个形状,而不是又一次用 paper 的形状。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from quant.core.types import OrderSide
from quant.execution.fill_log import append_fills, load_fills, measurable_fills
from quant.execution.tca import FillTCA


def _live_shaped_fill(arrival: float | None) -> FillTCA:
    """一笔**实盘形状**的成交:场馆没戳 arrival 时它就是 None。"""
    return FillTCA(
        market="crypto.spot",
        symbol="BTC/USDT",
        side=OrderSide.BUY,
        qty=1.0,
        decision_price=100.0,
        arrival_price=arrival,
        fill_price=100.5,
        scenario="central",
        ts=datetime(2026, 1, 2, tzinfo=UTC),
    )


def test_a_fill_with_no_arrival_survives_the_round_trip(tmp_path: Path) -> None:
    """核心契约:写得出去就必须读得回来。"""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(None)], source="ccxt")

    (rec,) = load_fills(p)

    assert rec.fill.arrival_price is None
    assert rec.fill.fill_price == 100.5


def test_it_is_not_silently_dropped(tmp_path: Path) -> None:
    """把 TypeError 加进 guard 也能让上一条变绿——但那会**静默丢掉这笔成交**。
    一条没有 arrival 的实盘成交仍然是一笔成交;丢掉它会低估成交数、污染 TCA 样本量。
    guard 的职责是"最后一行写坏了别把整段历史带走",不是"解码写错了就假装没这条"。"""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(None), _live_shaped_fill(101.0)], source="ccxt")

    assert len(load_fills(p)) == 2


def test_one_unreadable_line_still_does_not_take_the_history(tmp_path: Path) -> None:
    """既有契约不能回归:真正写坏的一行仍应被跳过,而不是让整段历史消失。"""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(100.2)], source="ccxt")
    with p.open("a", encoding="utf-8") as fh:
        fh.write('{"market": "x", "symbol"\n')  # torn last line

    assert len(load_fills(p)) == 1


def test_the_tca_layer_already_knows_what_to_do_with_a_missing_arrival() -> None:
    """修解码之前先确认下游不会接着崩——否则只是把崩溃往后挪一格。

    这也钉住了领域语义:没有 arrival 时 delay **不可测**(报 0 并标记 unknown),
    而 IS 依然可信,因为它只需要决策价和成交价。
    """
    f = _live_shaped_fill(None)

    assert f.arrival_known is False
    assert f.delay_bps == 0.0  # 未测量,不是"零延迟"
    assert f.is_bps > 0  # decision -> fill,永远可测
    assert f.trading_bps > 0  # 以决策价为基准,丢了延迟不能连滑点一起丢


def test_a_paper_fill_reports_a_genuine_zero_delay_not_an_unknown_one() -> None:
    """对照:纸面成交是瞬时的,arrival == decision 是**真实的 0**。
    把它和"未测量"混同,正是 tca.py:56-58 明确拒绝的事。"""
    f = _live_shaped_fill(100.0)

    assert f.arrival_known is True
    assert f.delay_bps == 0.0

    # 两者的 delay_bps 都是 0.0,但语义相反——只有 arrival_known 能区分
    assert _live_shaped_fill(None).delay_bps == f.delay_bps
    assert _live_shaped_fill(None).arrival_known != f.arrival_known


def test_measurable_is_about_the_source_not_the_arrival(tmp_path: Path) -> None:
    """一笔缺 arrival 的**实盘**成交仍然是"可测量的"(它来自场馆而非滑点旋钮)。
    把 measurable 和 arrival 绑定会悄悄把实盘成交移出成本巡检的样本。"""
    p = tmp_path / "fills.jsonl"
    append_fills(p, [_live_shaped_fill(None)], source="ccxt")

    assert len(measurable_fills(load_fills(p))) == 1
