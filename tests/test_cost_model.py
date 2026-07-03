"""cost_model — the committed, measured per-market cost triple (aggressive/central/conservative).

Behavior tests through the public seam: the scenarios are ordered, cn.stock's fee closes the
stamp-tax gap that raw instrument_spec misses, and a market absent from the recorded artifact
degrades to the yaml fee schedule."""

from __future__ import annotations

import pytest

from quant.core.cost_model import (
    CostProfile,
    cost_bps,
    cost_profile,
    default_cost_scenario,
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
    # cost at the config default scenario — not the academic 5.0. This is the "全聚德" global default.
    got = resolve_fee_bps(None, market="cn.stock", scenario=None)
    assert got == cost_bps("cn.stock", "central")
    assert got != 5.0
