"""``quant.data.feed`` 整包已退休(qs-6yyk.2, 收缩 epic qs-6yyk)。

证据(审计 D1 + X12, PROBED): ``FeedTransport`` 唯一实现是 ``feed/replay.py::ReplayTransport``
(测试替身); ``LiveFeed`` 唯一实现是 ``ReconnectingFeed`` ; src/research/scripts 入站 0(仅
``tests/data/feed/`` 5 个文件消费); 运行时探针 —— 9 个生产入口加载 200 个 quant 模块,
``quant.data.feed`` 不在其中; ``execution/engine.py``(``LiveEngine``, ADR-0010 KEEP)不
import feed; ``docs/architecture/live-and-event-driven.md`` 自述「仓内无 vendor
transport」; ADR-0008 把 L1 feed handler 归为 Nautilus ``DataClient`` 原生。
``feed/marks.py::FeedMarks`` 「shaped for LiveHeartbeat.run」但 ``execution/heartbeat.py``
从不 import 它 —— 随包一并退休(heartbeat 自身去留是另一票 qs-6yyk.26, 本探针不碰
``quant.execution.heartbeat``)。

这是 task 票的收尾探针, 不是 bug 探针: 同一 PR 内先红后绿, 所以**不带** xfail 标记 ——
它的角色是永久回归守卫(有人再把 ``quant.data.feed`` 加回来会立刻红)。

阳性对照钉住的是「探针测的是 feed 包, 不是 quant.data 整体」: ``quant.data.base.DataSource``
/ ``quant.execution.engine.LiveEngine`` / ``quant.execution.heartbeat`` 仍可 import。
"""

from __future__ import annotations

from importlib.util import find_spec


def test_feed_package_is_gone() -> None:
    assert find_spec("quant.data.feed") is None, (
        "quant.data.feed 应已退休(零 vendor transport、零 src 消费者, 见 qs-6yyk.2)"
    )


def test_feed_submodules_are_gone() -> None:
    # find_spec() raises ModuleNotFoundError (rather than returning None) when the
    # *parent* package is already absent -- which is exactly the retired state here.
    for module in (
        "quant.data.feed.base",
        "quant.data.feed.events",
        "quant.data.feed.marks",
        "quant.data.feed.reconnect",
        "quant.data.feed.replay",
        "quant.data.feed.sequencer",
    ):
        try:
            spec = find_spec(module)
        except ModuleNotFoundError:
            spec = None
        assert spec is None, f"{module} 应已随 quant.data.feed 一并退休"


def test_data_front_door_no_longer_exports_feed_names() -> None:
    import quant.data as data

    retired = {
        "LiveFeed",
        "FeedTransport",
        "ReconnectingFeed",
        "ReplayFeed",
        "ReplayTransport",
        "FeedMarks",
        "FeedSequencer",
        "FeedGap",
        "pump_marks",
    }
    assert retired.isdisjoint(set(data.__all__))
    assert not any(hasattr(data, name) for name in retired)


def test_surviving_data_front_door_still_importable_positive_control() -> None:
    """阳性对照: 同一判据施加在存活模块上必须为「在」—— 证明探针测的是 feed, 不是拼写。"""
    assert find_spec("quant.data.base") is not None
    assert find_spec("quant.data.tick") is not None  # 并列 typed family, 不受影响

    from quant.data import DataSource, load_bars

    assert DataSource is not None
    assert callable(load_bars)


def test_live_engine_still_importable_positive_control() -> None:
    """execution/engine.py(LiveEngine, ADR-0010 KEEP)从不 import feed, 不受本票影响。"""
    from quant.execution.engine import LiveEngine

    assert LiveEngine is not None


def test_heartbeat_still_importable_positive_control() -> None:
    """FeedMarks 随包退休, 但 execution/heartbeat.py 本身去留是另一票(qs-6yyk.26), 不碰。"""
    import quant.execution.heartbeat as heartbeat

    assert heartbeat is not None
