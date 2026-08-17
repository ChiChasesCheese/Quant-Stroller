"""qs-6yyk.10 — backtest/execution 零调用收缩的可执行形式(ADR-0012)。

审计(T5/T7/T8/T13)主张四组东西在生产路径上零调用:

* (a) ``quant.execution.policy`` / ``quant.execution.optimal_execution`` 与 ``LiveEngine`` 的
  ``policy`` / ``ac_batch`` 分支 —— 生产 ``LiveEngine(...)`` 四处(daily.py 三处、track.py)从不传;
* (b) ``quant.backtest.costs`` 的五个 CostModel 适配器里 ``ProfileCost`` / ``ExecutionStyleCost`` /
  ``RealisticCost`` 与 ``FlatCost(bps)`` 数值同构(``np.allclose``),harness 只经
  ``as_cost_model`` → Flat/Panel;
* (c) ``quant.backtest.exit_backtest`` / ``quant.backtest.xs_exits`` 只剩 research 消费者;
* (d) ``quant.backtest.slippage`` / ``quant.strategy.event_window`` 等小件零调用。

这是 task 票而非 bug 票,所以**不**用 strict-xfail:探针在收缩前红、收缩后绿,并从此作为
回归守卫 —— 谁把 ``ExecutionPolicy`` 或 AC 分批再接回 ``LiveEngine``,这里先响。

阳性对照钉住「删的是零调用件,不是缝本身」:``LiveEngine.tick`` / ``ProtectionManager`` /
``corwin_schultz_spread_bps``(cost_profile 测量管线出处)/ ``ExecutionModel``
(``research/maker_taker_costwall.py`` 用)必须还在。
"""

from __future__ import annotations

import importlib
import inspect
from importlib.util import find_spec

import pytest

_RETIRED_MODULES = (
    "quant.execution.policy",
    "quant.execution.optimal_execution",
    "quant.backtest.exit_backtest",
    "quant.backtest.xs_exits",
    "quant.backtest.slippage",
    "quant.strategy.event_window",
)


@pytest.mark.parametrize("module", _RETIRED_MODULES)
def test_retired_module_is_gone(module: str) -> None:
    assert find_spec(module) is None, f"{module} 仍可导入 —— qs-6yyk.10 收缩未落地"


def test_live_engine_has_no_policy_or_ac_batch_knobs() -> None:
    from quant.execution.engine import LiveEngine

    params = inspect.signature(LiveEngine.__init__).parameters
    assert "policy" not in params
    assert "ac_batch" not in params
    assert not hasattr(importlib.import_module("quant.execution.engine"), "AcBatchConfig")


def test_costs_module_has_only_flat_and_panel_adapters() -> None:
    costs = importlib.import_module("quant.backtest.costs")
    for gone in ("ExecutionStyleCost", "ProfileCost", "RealisticCost"):
        assert not hasattr(costs, gone), f"quant.backtest.costs.{gone} 仍在"
    # cost_profile 驱动的工厂顶替 ProfileCost —— 同一个 seam,不再是第三个类
    assert callable(costs.profile_cost)


def test_execution_package_no_longer_exports_the_retired_names() -> None:
    execution = importlib.import_module("quant.execution")
    for gone in ("ExecutionPolicy", "OrderIntent", "AcBatchConfig", "optimal_execution_trajectory"):
        assert gone not in execution.__all__
        assert not hasattr(execution, gone)


# --------------------------------------------------------------------------- positive controls


def test_the_live_tick_seam_survives_positive_control() -> None:
    from quant.execution.engine import LiveEngine

    assert callable(LiveEngine.tick)
    params = inspect.signature(LiveEngine.__init__).parameters
    assert {"router", "risk", "clearance", "min_trade_notional"} <= set(params)


def test_protection_manager_survives_positive_control() -> None:
    from quant.execution.protections import ProtectionManager

    assert inspect.isclass(ProtectionManager)


def test_cost_measurement_functions_survive_positive_control() -> None:
    from quant.backtest.costs import (
        FlatCost,
        PanelCost,
        as_cost_model,
        corwin_schultz_spread_bps,
        realistic_cost_bps,
        sqrt_impact_bps,
    )

    for fn in (corwin_schultz_spread_bps, sqrt_impact_bps, realistic_cost_bps, as_cost_model):
        assert callable(fn)
    assert inspect.isclass(FlatCost) and inspect.isclass(PanelCost)


def test_execution_model_survives_positive_control() -> None:
    from quant.backtest.execution import ExecutionModel

    assert inspect.isclass(ExecutionModel)
    assert callable(ExecutionModel.from_market)


def test_strategy_exits_survive_positive_control() -> None:
    from quant.strategy.exits import ExitPolicy, simulate_exits

    assert inspect.isclass(ExitPolicy) and callable(simulate_exits)
