"""cost_model — the committed, measured per-market cost triple (aggressive/central/conservative).

Behavior tests through the public seam: the scenarios are ordered, cn.stock's fee closes the
stamp-tax gap that raw instrument_spec misses, and a market absent from the recorded artifact
degrades to the yaml fee schedule."""

from __future__ import annotations

import pytest

from quant.core.cost_model import (
    CostProfile,
    CostScenario,
    cost_bps,
    cost_profile,
    default_cost_scenario,
    market_min_fee,
    min_fee_floor_bps,
    resolve_fee_bps,
)


def test_cost_profile_scenarios_are_ordered() -> None:
    p = cost_profile("cn.stock")
    assert isinstance(p, CostProfile)
    assert p.aggressive.total_bps < p.central.total_bps < p.conservative.total_bps


def test_cn_central_fee_includes_amortized_stamp_tax() -> None:
    # raw instrument_spec reads only commission_bps=2.5 and misses the 5bps sell-side stamp tax;
    # the measured profile amortizes it over the round-trip -> ~5bps one-way fee.
    assert cost_profile("cn.stock").central.fee_bps >= 5.0


def test_cost_bps_defaults_to_central_and_selects_scenario() -> None:
    assert cost_bps("us.stock") == pytest.approx(cost_profile("us.stock").central.total_bps)
    assert cost_bps("us.stock", "aggressive") < cost_bps("us.stock", "conservative")


def test_round_trip_is_two_one_ways() -> None:
    p = cost_profile("crypto.spot")
    assert p.round_trip_bps("central") == pytest.approx(2 * p.one_way_bps("central"))


def test_all_four_markets_are_measured() -> None:
    for m in ("us.stock", "cn.stock", "crypto.spot", "fx.spot"):
        assert cost_profile(m).central.total_bps > 0


def test_resolve_fee_bps_explicit_wins() -> None:
    # an explicitly-passed fee always wins — cost_scenario only fills an unset fee.
    assert resolve_fee_bps(7.0, market="cn.stock", scenario="conservative") == 7.0


def test_resolve_fee_bps_uses_scenario_when_unset() -> None:
    got = resolve_fee_bps(None, market="cn.stock", scenario="conservative")
    assert got == cost_bps("cn.stock", "conservative")


def test_resolve_fee_bps_academic_default_without_market() -> None:
    # no explicit fee, no scenario, NO market -> the preserved academic 5.0 default. A
    # market-agnostic experiment (no market=) is byte-for-byte unchanged.
    assert resolve_fee_bps(None, market=None, scenario=None) == 5.0


def test_default_cost_scenario_from_config() -> None:
    # the per-market default scenario is defined in config (yaml), not code.
    assert default_cost_scenario("cn.stock") == "central"
    assert default_cost_scenario("us.stock") == "central"


def test_resolve_fee_bps_named_market_uses_config_default() -> None:
    # naming a market (no explicit fee, no explicit scenario) now applies that market's MEASURED
    # cost at the config default scenario — not the academic 5.0. This is the blanket
    # ("Quanjude") global default.
    got = resolve_fee_bps(None, market="cn.stock", scenario=None)
    assert got == cost_bps("cn.stock", "central")
    assert got != 5.0


# --------------------------------------------------------------- min_fee (per-order floor)


def test_min_fee_floor_bps_converts_currency_to_bps() -> None:
    # 5-CNY floor on a 1,000-CNY single order = 50 bps; on a 1,000,000-CNY order = 0.05 bps.
    assert min_fee_floor_bps(5.0, 1_000.0) == pytest.approx(50.0)
    assert min_fee_floor_bps(5.0, 1_000_000.0) == pytest.approx(0.05)
    # US IB $1 floor on a $2,000 microcap order = 5 bps.
    assert min_fee_floor_bps(1.0, 2_000.0) == pytest.approx(5.0)


def test_min_fee_floor_bps_no_floor_or_no_order_is_zero() -> None:
    # boundary: no floor (min_fee<=0) or no order (notional<=0) -> 0 bps, never div-by-zero.
    assert min_fee_floor_bps(0.0, 1_000.0) == 0.0
    assert min_fee_floor_bps(5.0, 0.0) == 0.0
    assert min_fee_floor_bps(5.0, -10.0) == 0.0
    assert min_fee_floor_bps(-1.0, 1_000.0) == 0.0


def test_scenario_effective_fee_floors_small_orders() -> None:
    sc = CostScenario(fee_bps=2.5, spread_bps=3.0, impact_bps=1.0, min_fee=5.0)
    # tiny order: 5-CNY floor (50 bps) dominates the 2.5 bps proportional fee.
    assert sc.effective_fee_bps(1_000.0) == pytest.approx(50.0)
    assert sc.effective_total_bps(1_000.0) == pytest.approx(50.0 + 3.0 + 1.0)
    # large order: floor is a no-op, proportional fee wins.
    assert sc.effective_fee_bps(10_000_000.0) == pytest.approx(2.5)
    assert sc.effective_total_bps(10_000_000.0) == pytest.approx(2.5 + 3.0 + 1.0)


def test_scenario_effective_fee_critical_point_is_max_no_jump() -> None:
    # boundary: proportional fee == floor exactly (2.5 bps == 5 / notional * 1e4 -> notional=20,000).
    sc = CostScenario(fee_bps=2.5, spread_bps=0.0, impact_bps=0.0, min_fee=5.0)
    assert sc.effective_fee_bps(20_000.0) == pytest.approx(2.5)  # they meet, max is continuous
    assert sc.effective_fee_bps(19_999.0) > 2.5  # just below -> floor bites
    assert sc.effective_fee_bps(20_001.0) == pytest.approx(2.5)  # just above -> proportional


def test_scenario_effective_fee_backward_compatible_defaults() -> None:
    # min_fee default 0 and/or notional=None -> plain proportional fee (byte-for-byte unchanged).
    sc = CostScenario(fee_bps=2.5, spread_bps=3.0, impact_bps=1.0)
    assert sc.min_fee == 0.0
    assert sc.total_bps == pytest.approx(6.5)
    assert sc.effective_fee_bps(None) == 2.5
    assert sc.effective_total_bps(None) == pytest.approx(6.5)
    assert sc.effective_fee_bps(1_000.0) == 2.5  # no floor -> unchanged even on a tiny order
    assert sc.effective_total_bps(1_000.0) == pytest.approx(6.5)


def test_market_min_fee_from_yaml() -> None:
    # per-order floors live in config/markets/*.yaml fees block, not code.
    assert market_min_fee("cn.stock") == pytest.approx(5.0)
    assert market_min_fee("us.stock") == pytest.approx(1.0)
    # a market with no floor configured -> 0 (no-op).
    assert market_min_fee("crypto.spot") == 0.0


def test_cost_profile_carries_market_min_fee() -> None:
    # cost_profile injects the yaml floor onto every scenario (the artifact CSV has no min_fee).
    p = cost_profile("cn.stock")
    assert p.central.min_fee == pytest.approx(5.0)
    assert p.aggressive.min_fee == pytest.approx(5.0)
    assert p.conservative.min_fee == pytest.approx(5.0)


def test_resolve_fee_bps_notional_floors_small_orders() -> None:
    # naming a market + a small single-order notional applies the per-order floor.
    base = resolve_fee_bps(None, market="cn.stock", scenario="central")
    floored = resolve_fee_bps(None, market="cn.stock", scenario="central", notional=1_000.0)
    assert isinstance(floored, float)
    assert floored > base  # 5-CNY floor lifts a 1,000-CNY order's cost
    # a huge order sees no floor -> back to the measured proportional cost.
    big = resolve_fee_bps(None, market="cn.stock", scenario="central", notional=10_000_000.0)
    assert big == pytest.approx(base)


def test_resolve_fee_bps_notional_none_is_byte_identical() -> None:
    # backward compat: omitting notional reproduces the pre-min_fee result exactly.
    for scenario in ("aggressive", "central", "conservative"):
        assert resolve_fee_bps(None, market="cn.stock", scenario=scenario) == cost_bps(
            "cn.stock", scenario
        )
    # explicit fee still wins regardless of notional.
    assert resolve_fee_bps(7.0, market="cn.stock", scenario="central", notional=100.0) == 7.0
