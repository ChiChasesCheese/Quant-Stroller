"""qs-6yyk.10 -- executable form of the backtest/execution zero-caller shrink (ADR-0012).

**2026-08-18 user rule narrowed it**: statically "0 callers" != unused -- agents also import
tool modules ad hoc, so the shrink may only delete RETIRED / OUTDATED / DUPLICATE and keeps
capability modules. On that basis the four groups of claims were rechecked:

* (a) ``quant.execution.policy`` / ``quant.execution.optimal_execution`` and the ``policy`` /
  ``ac_batch`` branches of ``LiveEngine``, ``costs.ExecutionStyleCost`` -- **misjudged, restored**:
  execution style (maker/taker, AC slicing) is a capability, not a duplicate of Nautilus
  ``ExecAlgorithm`` on our ``LiveEngine`` path;
* (b) ``ProfileCost`` / ``RealisticCost`` in ``quant.backtest.costs`` are numerically isomorphic
  (``np.allclose``) to ``FlatCost(bps)`` / ``PanelCost(realistic_cost_bps(...))`` -- **confirmed
  duplicate**, folded into the ``profile_cost`` factory; ``ExecutionStyleCost`` is kept
  separately because it is a capability and not a duplicate;
* (c) ``quant.backtest.exit_backtest`` / ``quant.backtest.xs_exits`` have only research
  consumers left -- **confirmed OUTDATED**, moved to ``research/``;
* (d) ``quant.backtest.slippage`` (inlined into its consumers) and
  ``quant.backtest.turnover.portfolio_turnover`` (a true zero-caller duplicate) -- **confirmed
  shrink**; ``quant.strategy.event_window`` (the qs-lve.13 batch/bar-by-bar parity prover) and
  ``quant.portfolio.sizing.scale_to_gross`` -- **misjudged, restored**: both are tool/capability
  modules an agent may call ad hoc, not abandoned pieces.

The positive controls pin "what was deleted is the true duplicate, not the seam itself":
``LiveEngine.tick`` / ``ProtectionManager`` / ``corwin_schultz_spread_bps`` (provenance of the
cost_profile measurement pipeline) / ``ExecutionModel`` (used by
``research/maker_taker_costwall.py``) / the restored policy, optimal_execution, event_window,
ExecutionStyleCost and scale_to_gross must still be there.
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
    assert find_spec(module) is None, (
        f"{module} is still importable -- qs-6yyk.10 shrink not landed"
    )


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
        assert not hasattr(costs, gone), f"quant.backtest.costs.{gone} is still there"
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
