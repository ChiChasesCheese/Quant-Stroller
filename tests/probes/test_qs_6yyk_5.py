"""scheduler 收缩:删 triage flow + Prefect 1:1 包装折叠(jungle/alpha_queue)+ daily.py 去
sma_demo 非生产路径(qs-6yyk.5,收缩 epic qs-6yyk)。

证据(E9/E10 审计):

* ``scheduler/flows/triage.py``(``triage_flow`` @flow)0 个生产消费者 —— 唯一使用方是它
  自己的测试;``quant triage-run`` CLI 命令一直直调 ``run_triage_agent``,从未走这层包装。
* ``scheduler/flows/alpha_queue.py``(``alpha_queue_flow``)是 ``run_queue`` 的 1:1 ``@flow``
  包装,唯一调用方 ``research/alpha_queue_run.py --prefect`` —— 现在 ``--prefect`` 是
  no-op 别名,脚本永远直调 ``run_queue``。
* ``scheduler/flows/jungle_autoloop.py``(``jungle_autoloop_flow``)是
  ``quant.experiment.jungle_autoloop.run_autoloop`` 的第二层 Prefect 包装,``quant
  jungle-autoloop`` 是第三层 click 包装 —— 折叠成 CLI 直调 ``run_autoloop``,provider 组装
  逻辑(``default_providers``)随之搬进库(``quant.experiment.jungle_autoloop``),CLI 只剩
  参数校验 + 输出格式化。
* ``daily.py`` 里自标 ``NON-PROD`` 的 SMA-crossover demo 路径(``generate_signals`` /
  ``signals_to_target_weights`` / ``demo_broker`` / ``place_paper_orders`` / ``sma_demo=True``
  分支 / ``if __name__ == "__main__":`` demo 入口)整条删除 —— 生产消费者只有
  ``papertrack.track``(直走 ``LiveEngine``)和 ``daily_flow(book=BookSpec(...))``。
  ``flow_risk_manager`` 例外保留:它是 ``tests/probes/test_qs_t435.py`` 这条永久回归守卫的
  参照基线,不是交易路径的一部分。

这是收尾探针,不是 bug 探针:同一 PR 内先红后绿,不带 xfail —— 它的角色是永久回归守卫
(有人再把这些 Prefect 1:1 包装或 demo 路径加回来会立刻红)。
"""

from __future__ import annotations

import inspect
from importlib.util import find_spec

from click.testing import CliRunner

from quant.cli import cli


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


def test_triage_flow_module_is_gone() -> None:
    assert find_spec("quant.scheduler.flows.triage") is None, (
        "triage_flow 应已退休(0 个生产消费者,quant triage-run 一直直调 run_triage_agent)"
    )


def test_alpha_queue_flow_module_is_gone() -> None:
    assert find_spec("quant.scheduler.flows.alpha_queue") is None, (
        "alpha_queue_flow 应已退休(run_queue 的 1:1 Prefect 包装,唯一调用方已改直调)"
    )


def test_jungle_autoloop_flow_module_is_gone() -> None:
    assert find_spec("quant.scheduler.flows.jungle_autoloop") is None, (
        "jungle_autoloop_flow 应已退休(run_autoloop 的第二层 Prefect 包装,CLI 现在直调库)"
    )


def test_daily_flow_has_no_sma_demo_parameter() -> None:
    from quant.scheduler.flows.daily import daily_flow

    params = inspect.signature(daily_flow).parameters
    assert "sma_demo" not in params, "sma_demo=True 的 NON-PROD 分支应已整条删除"


def test_daily_module_has_no_demo_helpers() -> None:
    import quant.scheduler.flows.daily as daily

    for name in (
        "demo_broker",
        "generate_signals",
        "signals_to_target_weights",
        "place_paper_orders",
    ):
        assert not hasattr(daily, name), f"{name} 是已退休的 NON-PROD demo 路径,不该还在"


def test_default_eodhd_yahoo_fetcher_is_gone() -> None:
    """EODHD key 自 2026-07-31 起全 401(qs-08h7);production 消费者(daily patrol)已改走
    ``quant.data.ingest.default_source_for`` 而不是硬编码的死供应商。"""
    import quant.scheduler.flows.daily as daily

    assert not hasattr(daily, "default_eodhd_yahoo_fetcher")


# ---------------------------------------------------------- positive controls


def test_daily_flow_module_and_production_entries_still_importable_positive_control() -> None:
    from quant.scheduler.flows.daily import daily_flow, rebalance_book

    assert callable(daily_flow)
    assert callable(rebalance_book)


def test_jungle_autoloop_cli_still_listed_positive_control() -> None:
    assert "jungle-autoloop" in _root_help()


def test_triage_run_cli_still_listed_positive_control() -> None:
    """triage-run 是真正的生产入口(直调 run_triage_agent),与已退役的 triage_flow 无关。"""
    assert "triage-run" in _root_help()


def test_run_autoloop_still_importable_positive_control() -> None:
    from quant.experiment.jungle_autoloop import run_autoloop

    assert callable(run_autoloop)


def test_run_queue_still_importable_positive_control() -> None:
    from quant.experiment.alpha_queue import run_queue

    assert callable(run_queue)


def test_flow_risk_manager_kept_for_the_qs_t435_regression_guard_positive_control() -> None:
    """不是遗漏:``flow_risk_manager`` 没有交易路径调用方了,但
    ``tests/probes/test_qs_t435.py`` 拿它当参照基线,删掉它会悄悄丢掉那条回归守卫。"""
    from quant.scheduler.flows.daily import flow_risk_manager

    assert callable(flow_risk_manager)
