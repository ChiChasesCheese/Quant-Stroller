"""Tests-as-spec for crisis cost stress (cost x macro_risk_state) — report, not a kill gate.

Scout gap (execution-layer): static conservative cost_profile is "thin name + large clip",
not "the same name in Mar-2020". Spread multipliers calm=1x / alert=3x / crisis=10x are
frozen a priori; the report answers "does the promoted book still survive under crisis
spreads?" without feeding promote.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.core.cost_model import CostScenario
from quant.risk.crisis_cost import (
    CRISIS_SPREAD_MULTIPLIERS,
    CrisisCostStressReport,
    apply_crisis_costs,
    crisis_cost_stress_report,
    crisis_spread_multiplier,
    crisis_spread_tier,
    stressed_one_way_bps,
)


def _dates(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")


def test_spread_multipliers_are_frozen_a_priori() -> None:
    assert CRISIS_SPREAD_MULTIPLIERS == {"calm": 1.0, "alert": 3.0, "crisis": 10.0}


def test_crisis_spread_tier_maps_risk_off_score_to_three_buckets() -> None:
    idx = _dates(4)
    score = pd.Series([0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0], index=idx)
    tiers = crisis_spread_tier(score)
    assert list(tiers) == ["calm", "calm", "alert", "crisis"]
    mult = crisis_spread_multiplier(score)
    assert list(mult) == [1.0, 1.0, 3.0, 10.0]


def test_stressed_one_way_bps_multiplies_spread_only() -> None:
    base = CostScenario(fee_bps=5.0, spread_bps=10.0, impact_bps=2.0)
    assert stressed_one_way_bps(base, 1.0) == pytest.approx(17.0)
    assert stressed_one_way_bps(base, 3.0) == pytest.approx(5.0 + 30.0 + 2.0)
    assert stressed_one_way_bps(base, 10.0) == pytest.approx(5.0 + 100.0 + 2.0)


def test_apply_crisis_costs_scales_drag_with_multiplier_and_turnover() -> None:
    idx = _dates(3)
    # one-way turnover = 1.0 each day after the first → round-trip notional = 2.0
    gross = pd.Series([0.01, 0.01, 0.01], index=idx)
    turnover = pd.Series([0.0, 1.0, 1.0], index=idx)
    base = CostScenario(fee_bps=0.0, spread_bps=10.0, impact_bps=0.0)
    mult = pd.Series([1.0, 1.0, 10.0], index=idx)
    net = apply_crisis_costs(gross, turnover, base, mult)
    # day0: no trade → net = gross; day1: cost = 2.0 * 10bps = 20bps; day2: 2.0 * 100bps
    assert net.iloc[0] == pytest.approx(0.01)
    assert net.iloc[1] == pytest.approx(0.01 - 2.0 * 10.0 / 1e4)
    assert net.iloc[2] == pytest.approx(0.01 - 2.0 * 100.0 / 1e4)


def test_crisis_cost_stress_report_is_advisory_not_a_kill_gate() -> None:
    n = 120
    dates = _dates(n)
    names = ["A", "B"]
    # Alternate full long A / full long B → high turnover so spread stress bites.
    rows = [[1.0, 0.0] if i % 2 == 0 else [0.0, 1.0] for i in range(n)]
    weights = pd.DataFrame(rows, index=dates, columns=names)
    rng = np.random.default_rng(0)
    asset_ret = pd.DataFrame(rng.normal(0.001, 0.01, (n, 2)), index=dates, columns=names)
    # Half calm, half crisis so state-linked differs from base.
    score = pd.Series(np.where(np.arange(n) < n // 2, 0.0, 1.0), index=dates)

    rep = crisis_cost_stress_report(
        weights,
        asset_ret,
        score,
        market="us.stock",
        scenario="central",
        book="demo_book",
    )
    assert isinstance(rep, CrisisCostStressReport)
    assert rep.is_kill_gate is False
    assert rep.book == "demo_book"
    assert {"base", "state_linked", "static_alert", "static_crisis"}.issubset(rep.scenarios.index)
    assert {"sharpe", "total_return", "max_drawdown", "mean_spread_mult"}.issubset(
        rep.scenarios.columns
    )
    # Static crisis (always 10x) must drag harder than base (1x) on a high-turnover book.
    assert (
        rep.scenarios.loc["static_crisis", "total_return"]
        < rep.scenarios.loc["base", "total_return"]
    )
    # Tier days accounted for under the state-linked path.
    assert set(rep.tier_days.index) == {"calm", "alert", "crisis"}
    assert int(rep.tier_days.sum()) == n


def test_crisis_cost_stress_report_survives_flag_is_informational() -> None:
    """``survives_crisis`` is a report field only — never raised as GateResult / promote input."""
    n = 80
    dates = _dates(n)
    weights = pd.DataFrame(1.0, index=dates, columns=["A"])  # zero turnover → costs never bite
    asset_ret = pd.DataFrame(0.002, index=dates, columns=["A"])
    score = pd.Series(1.0, index=dates)  # crisis tier every day
    rep = crisis_cost_stress_report(
        weights, asset_ret, score, market="us.stock", scenario="central", book="flat"
    )
    assert rep.survives_crisis is True  # flat book + positive drift
    assert rep.is_kill_gate is False
