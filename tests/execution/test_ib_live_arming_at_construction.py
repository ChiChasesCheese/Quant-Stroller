"""实盘武装闸必须装在**构造入口**,不是在一条默认不走的岔路上(qs-qi6c)。

`require_live_armed_venue` 是通往真钱的 fail-closed 门,而 `ib_node.py` 的模块 docstring
断言 IB 走了这道门。它没有:该调用位于 `build_ib_gateway_config` 内,而那个函数只在
`dockerized=True` 时被构造 —— 三处默认值都是 `False`,因为本模块刻意跑自己的容器。

复现(未武装、磁盘无 attestation):

    build_ib_node_config(trading_mode="live", orders_enabled=True, load_ids={"AAPL.IBKR"})
    -> exec_clients ['INTERACTIVE_BROKERS'], port 4001(**实盘**端口), dockerized_gateway None

既有的五个测试调用点**全部**指向 `build_ib_gateway_config` —— 它们证明的是
「没人走的那扇门是锁着的」。所以本文件测的是**所有实盘路径都必经的那个构造点**。

一条 fail-closed 门的价值不在于逻辑写得对,而在于**下一个调用方绕不过去**。
一个断言了不存在的保护的 docstring,比没有 docstring 更危险。
"""

from __future__ import annotations

import pytest

from quant.config import settings
from quant.execution.live_arming import LiveArmingError


@pytest.fixture(autouse=True)
def _unarmed(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    """未武装,且 attestation 目录为空 —— 这是任何开发机/CI 的默认状态。"""
    monkeypatch.setenv("LIVE_ARMED", "false")
    monkeypatch.setenv("LIVE_ARMING_DIR", str(tmp_path / "arming"))
    settings.cache_clear()
    yield
    settings.cache_clear()


def test_a_live_node_cannot_be_built_unarmed() -> None:
    """核心契约:未武装就构造不出连实盘端口的节点。"""
    from quant.execution.ib_node import build_ib_node_config

    with pytest.raises(LiveArmingError):
        build_ib_node_config(
            trading_mode="live", orders_enabled=True, load_ids=frozenset({"AAPL.IBKR"})
        )


def test_read_only_live_is_refused_too() -> None:
    """只读也连的是实盘端口(4001)。fail-closed 不因为「这次不下单」就放行——
    一个连上实盘账户的只读会话仍然会读到真实持仓,而下一次改动只需把 orders_enabled 翻成 True。"""
    from quant.execution.ib_node import build_ib_node_config

    with pytest.raises(LiveArmingError):
        build_ib_node_config(
            trading_mode="live", orders_enabled=False, load_ids=frozenset({"AAPL.IBKR"})
        )


def test_the_gate_does_not_depend_on_the_dockerized_branch() -> None:
    """这条钉死本 bug 的**成因**:守卫不能只在 dockerized=True 时生效。

    没有这一条,把守卫加进 dockerized 分支也能让上面两条变绿——而那正是现状。
    """
    from quant.execution.ib_node import build_ib_node_config

    for dockerized in (False, True):
        with pytest.raises(LiveArmingError):
            build_ib_node_config(
                trading_mode="live",
                orders_enabled=True,
                dockerized=dockerized,
                load_ids=frozenset({"AAPL.IBKR"}),
            )


def test_paper_is_never_gated() -> None:
    """paper 不查武装——否则日常开发和 CI 全部瘫痪,而一道让人绕开的闸等于没有闸。"""
    from quant.execution.ib_node import build_ib_node_config

    cfg = build_ib_node_config(
        trading_mode="paper", orders_enabled=True, load_ids=frozenset({"AAPL.IBKR"})
    )
    assert cfg.exec_clients


def test_an_armed_operator_can_still_build_it(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """闸必须能开——否则它不是闸,是墙。"""
    from quant.execution.ib_node import IB_VENUE, build_ib_node_config
    from quant.execution.live_arming import record_sandbox_smoke_venue

    monkeypatch.setenv("LIVE_ARMED", "true")
    settings.cache_clear()
    record_sandbox_smoke_venue(IB_VENUE)

    cfg = build_ib_node_config(
        trading_mode="live", orders_enabled=True, load_ids=frozenset({"AAPL.IBKR"})
    )
    assert cfg.exec_clients
