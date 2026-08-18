"""qs-6yyk.10 — backtest/execution 零调用收缩的可执行形式(ADR-0012)。

**2026-08-18 用户规则收窄**:静态"0 调用者"≠未用 —— agent 也会临时 import 工具模块,shrink
只能删 RETIRED / OUTDATED / DUPLICATE,能力模块(capability)留下。据此复核四组主张:

* (a) ``quant.execution.policy`` / ``quant.execution.optimal_execution`` 与 ``LiveEngine`` 的
  ``policy`` / ``ac_batch`` 分支、``costs.ExecutionStyleCost`` —— **误判,已恢复**:执行风格
  (maker/taker、AC 分批)是能力,不是 Nautilus ``ExecAlgorithm`` 在我们 ``LiveEngine`` 路径里的
  重复实现;
* (b) ``quant.backtest.costs`` 的 ``ProfileCost`` / ``RealisticCost`` 与 ``FlatCost(bps)`` /
  ``PanelCost(realistic_cost_bps(...))`` 数值同构(``np.allclose``)——**确认是重复**,折叠为
  ``profile_cost`` 工厂,``ExecutionStyleCost`` 因为是能力而非重复,单独保留;
* (c) ``quant.backtest.exit_backtest`` / ``quant.backtest.xs_exits`` 只剩 research 消费者 ——
  **确认是 OUTDATED**,迁 ``research/``;
* (d) ``quant.backtest.slippage``(内联进消费者)、``quant.backtest.turnover.portfolio_turnover``
  (真零调用重复)——**确认收缩**;``quant.strategy.event_window``(qs-lve.13 batch/bar-by-bar
  parity prover)、``quant.portfolio.sizing.scale_to_gross`` —— **误判,已恢复**:都是 agent 可能
  临时调用的工具/能力模块,不是废弃件。

阳性对照钉住「删的是真重复,不是缝本身」:``LiveEngine.tick`` / ``ProtectionManager`` /
``corwin_schultz_spread_bps``(cost_profile 测量管线出处)/ ``ExecutionModel``
(``research/maker_taker_costwall.py`` 用)/ 恢复的 policy·optimal_execution·event_window·
ExecutionStyleCost·scale_to_gross 必须还在。
"""

from __future__ import annotations

import importlib
import inspect
from importlib.util import find_spec

import pytest

# Still RETIRED (OUTDATED/DUPLICATE, not a capability agents reach for ad hoc).
_RETIRED_MODULES = (
    "quant.backtest.exit_backtest",
    "quant.backtest.xs_exits",
    "quant.backtest.slippage",
)


@pytest.mark.parametrize("module", _RETIRED_MODULES)
def test_retired_module_is_gone(module: str) -> None:
    assert find_spec(module) is None, f"{module} 仍可导入 —— qs-6yyk.10 收缩未落地"


def test_turnover_module_has_no_portfolio_turnover_duplicate() -> None:
    """``portfolio_turnover`` was a true zero-call duplicate of ``cost_drag``'s traded-notional
    math — stays retired. The ``turnover`` module itself (with ``cost_drag``) is not."""
    turnover = importlib.import_module("quant.backtest.turnover")
    assert not hasattr(turnover, "portfolio_turnover")
    assert callable(turnover.cost_drag)


def test_costs_module_collapsed_profile_and_realistic_but_kept_execution_style() -> None:
    """``ProfileCost``/``RealisticCost`` were the ``profile_cost`` factory and
    ``PanelCost(realistic_cost_bps(...))`` written out as classes — true duplicates, gone.
    ``ExecutionStyleCost`` wraps a real capability (maker/taker style) and stays a class."""
    costs = importlib.import_module("quant.backtest.costs")
    for gone in ("ProfileCost", "RealisticCost"):
        assert not hasattr(costs, gone), f"quant.backtest.costs.{gone} 仍在"
    assert callable(costs.profile_cost)
    assert inspect.isclass(costs.ExecutionStyleCost)


# --------------------------------------------------------------------------- positive controls
# (a) policy / optimal_execution / AC batching / ExecutionStyleCost — capability, not duplicate.


def test_execution_policy_module_survives_positive_control() -> None:
    assert find_spec("quant.execution.policy") is not None
    from quant.execution.policy import ExecutionPolicy, OrderIntent

    assert inspect.isclass(ExecutionPolicy) and inspect.isclass(OrderIntent)


def test_optimal_execution_module_survives_positive_control() -> None:
    assert find_spec("quant.execution.optimal_execution") is not None
    from quant.execution.optimal_execution import ExecutionSchedule, optimal_execution_trajectory

    assert callable(optimal_execution_trajectory)
    assert inspect.isclass(ExecutionSchedule)


def test_live_engine_still_has_policy_and_ac_batch_knobs() -> None:
    from quant.execution.engine import AcBatchConfig, LiveEngine

    params = inspect.signature(LiveEngine.__init__).parameters
    assert "policy" in params
    assert "ac_batch" in params
    assert inspect.isclass(AcBatchConfig)


def test_execution_package_still_exports_the_policy_and_ac_names() -> None:
    execution = importlib.import_module("quant.execution")
    for kept in ("ExecutionPolicy", "OrderIntent", "AcBatchConfig", "optimal_execution_trajectory"):
        assert kept in execution.__all__
        assert getattr(execution, kept) is not None


def test_execution_style_cost_survives_positive_control() -> None:
    from quant.backtest.costs import ExecutionStyleCost

    assert inspect.isclass(ExecutionStyleCost)


# --------------------------------------------------------------------------- positive controls
# (item 2) event_window — qs-lve.13 batch-vs-bar-by-bar parity prover.


def test_event_window_module_survives_positive_control() -> None:
    assert find_spec("quant.strategy.event_window") is not None
    from quant.strategy.event_window import verify_parity

    assert callable(verify_parity)


# --------------------------------------------------------------------------- positive controls
# (item 3) sizing.scale_to_gross


def test_scale_to_gross_survives_positive_control() -> None:
    from quant.portfolio.sizing import scale_to_gross

    assert callable(scale_to_gross)


# --------------------------------------------------------------------------- positive controls
# (kept from the original probe — never in question)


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
