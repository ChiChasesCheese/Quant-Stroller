"""cost_model edge branches not covered by the happy-path suite in tests/backtest.

Mirror: tests/backtest/test_cost_model.py — hermetic, no network."""

from __future__ import annotations

import pytest

from quant.core.cost_model import CostProfile, CostScenario


def test_cost_profile_scenario_rejects_unknown_name() -> None:
    p = CostProfile(
        market="us.stock",
        aggressive=CostScenario(fee_bps=1.0, spread_bps=0.0, impact_bps=0.0),
        central=CostScenario(fee_bps=2.0, spread_bps=0.0, impact_bps=0.0),
        conservative=CostScenario(fee_bps=3.0, spread_bps=0.0, impact_bps=0.0),
    )
    with pytest.raises(ValueError, match="scenario must be one of"):
        p.scenario("optimistic")
    assert p.scenario("central").fee_bps == 2.0
