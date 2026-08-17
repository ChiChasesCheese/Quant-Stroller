"""cost_model minute cadence (qs-uci7) — the key to the v0.7 minute research gate (ADR-0011).

A daily-cadence ``cost_profile`` reused for a minute-frequency book silently understates cost
(the ticket's core claim: "日频的cost_profile用在分钟上会严重低估"). These tests pin down the
honest fix: a distinct, separately-measured ``cadence="minute"`` tier that (a) is always more
expensive than the daily tier it corresponds to — so nobody can quietly shrink it back below
daily — and (b) raises rather than silently degrading for a market that genuinely hasn't been
measured at minute grain yet (cn.stock, fx.spot)."""

from __future__ import annotations

import pytest

from quant.backtest.costs import ProfileCost
from quant.core.cost_model import cost_bps, cost_profile

_MEASURED_MINUTE_MARKETS = ("us.stock", "crypto.spot")
_UNMEASURED_MINUTE_MARKETS = ("cn.stock", "fx.spot")
_SCENARIOS = ("aggressive", "central", "conservative")


def test_daily_default_cadence_is_unchanged() -> None:
    # cadence="daily" is the implicit default everywhere else in the codebase — omitting the
    # kwarg must reproduce exactly what cost_profile() returned before qs-uci7.
    p = cost_profile("us.stock")
    assert p.cadence == "daily"
    assert p.central.total_bps == pytest.approx(2.8)


@pytest.mark.parametrize("market", _MEASURED_MINUTE_MARKETS)
def test_minute_profile_is_a_distinct_measured_tier(market: str) -> None:
    p = cost_profile(market, cadence="minute")
    assert p.cadence == "minute"
    assert p.market == market
    assert isinstance(p.central.total_bps, float)


@pytest.mark.parametrize("market", _MEASURED_MINUTE_MARKETS)
@pytest.mark.parametrize("scenario", _SCENARIOS)
def test_minute_cost_strictly_exceeds_daily_cost(market: str, scenario: str) -> None:
    # The guard the ticket asks for: prevent a future edit from shrinking the minute tier back
    # to (or below) the daily one — a minute book must never look cheaper than a daily book.
    daily = cost_profile(market).scenario(scenario).total_bps
    minute = cost_profile(market, cadence="minute").scenario(scenario).total_bps
    assert minute > daily, f"{market}/{scenario}: minute {minute} must exceed daily {daily}"
    # Not just "epsilon higher" — every measured cell here is at least 15% above its daily
    # counterpart (actual measured range is 1.17x-4.0x; 1.1x leaves comfortable margin without
    # being a made-up round number the calibration has to hit exactly).
    assert minute >= 1.1 * daily


def test_us_stock_minute_central_reflects_the_measured_ushape_multiplier() -> None:
    # The strongest evidence this ticket produced: real 1m EODHD Corwin-Schultz half-spread is
    # measurably wider in the first 30 minutes of the US session than at midday (own measurement,
    # research/probes/adhoc_measure_ushape.py: SPY 1.63x, AAPL 2.65x). us.stock central applies a
    # 2.0x multiplier to the frequency-sensitive legs (spread+impact; fee is schedule-driven and
    # frequency-invariant) — comfortably below the actual 1.93x realized ratio, so this pins the
    # "significantly higher" requirement with real headroom, not a coin-flip margin.
    daily = cost_profile("us.stock").central.total_bps
    minute = cost_profile("us.stock", cadence="minute").central.total_bps
    assert minute >= 1.8 * daily
    assert minute == pytest.approx(5.4, abs=0.05)
    assert daily == pytest.approx(2.8, abs=0.05)


@pytest.mark.parametrize("market", _UNMEASURED_MINUTE_MARKETS)
def test_unmeasured_minute_market_raises_instead_of_faking_a_number(market: str) -> None:
    # cn.stock: fornax jqdata is daily-only, no intraday CN source wired yet.
    # fx.spot: Corwin-Schultz is already documented as meaningless for dealer-quoted FX even at
    # daily grain (see cost_profile's daily fx.spot rows) — minute grain has the same problem
    # plus no accessible tick/quote data. Both are honest TODOs, not invented rows.
    with pytest.raises(ValueError, match="no 'minute' cost profile measured"):
        cost_profile(market, cadence="minute")


def test_cost_bps_forwards_cadence() -> None:
    assert cost_bps("us.stock", "central", cadence="minute") == pytest.approx(
        cost_profile("us.stock", cadence="minute").central.total_bps
    )
    with pytest.raises(ValueError):
        cost_bps("cn.stock", "central", cadence="minute")


def test_profile_cost_adapter_defaults_to_daily_and_accepts_minute() -> None:
    daily = ProfileCost(market="us.stock", scenario="central")
    minute = ProfileCost(market="us.stock", scenario="central", cadence="minute")
    assert daily.cadence == "daily"
    assert minute.cadence == "minute"
    assert minute.bps > daily.bps
    assert daily.bps == pytest.approx(cost_profile("us.stock").central.total_bps)
    assert minute.bps == pytest.approx(cost_profile("us.stock", cadence="minute").central.total_bps)


def test_min_fee_floor_still_applies_at_minute_cadence() -> None:
    # the per-order broker floor (IB $1/order) is a schedule fact, cadence-invariant — it must
    # still be stamped onto the minute profile's scenarios exactly like the daily ones.
    p = cost_profile("us.stock", cadence="minute")
    assert p.central.min_fee == pytest.approx(1.0)
