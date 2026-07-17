"""execution — generalized maker/taker cost model.

Tests target ``crypto.spot`` / ``fx.spot`` (which already split taker/maker in their
yaml) plus the ``us.stock`` / ``cn.stock`` fallback paths, so they don't depend on any
yaml-config change. The contract: a single signed-bps ``cost_bps()`` that
``run_experiment(fee_bps=...)`` consumes, with NEGATIVE fees = maker rebate (Nautilus
sign convention)."""

from __future__ import annotations

from typing import Any

import pytest

from quant.backtest import execution
from quant.backtest.execution import ExecutionModel, FeeSpec


def test_feespec_from_market_crypto_reads_taker_maker_slippage() -> None:
    fee = FeeSpec.from_market("crypto.spot")
    assert fee.taker_bps == 10.0
    assert fee.maker_bps == 10.0
    assert fee.slippage_bps == 5.0


def test_feespec_from_market_fx_reads_taker_maker_slippage() -> None:
    fee = FeeSpec.from_market("fx.spot")
    assert fee.taker_bps == 2.0
    assert fee.maker_bps == 2.0
    assert fee.slippage_bps == 1.0


def _patch_fees(monkeypatch: pytest.MonkeyPatch, fees: dict[str, Any]) -> None:
    """Force ``FeeSpec.from_market`` to read a synthetic ``fees:`` block.

    Patches the ``market_config`` symbol the module imported, so the fallback
    *logic* is exercised deterministically regardless of what the live
    us/cn yamls happen to carry (those are owned by the yaml-config agent)."""
    monkeypatch.setattr(execution, "market_config", lambda _market: {"fees": fees})


def test_feespec_fallback_commission_free_no_bps(monkeypatch: pytest.MonkeyPatch) -> None:
    # Commission-free, per-share-only market (us.stock shape): no taker_bps, no
    # maker_bps, no commission_bps -> taker falls back to ~0, maker mirrors taker.
    _patch_fees(monkeypatch, {"commission_per_share": 0.0, "slippage_bps": 2})
    fee = FeeSpec.from_market("anything")
    assert fee.taker_bps == 0.0
    assert fee.maker_bps == 0.0
    assert fee.slippage_bps == 2.0


def test_feespec_fallback_to_commission_bps(monkeypatch: pytest.MonkeyPatch) -> None:
    # commission_bps-only market (cn.stock shape): no taker/maker split ->
    # taker = commission_bps, maker mirrors taker.
    _patch_fees(monkeypatch, {"commission_bps": 2.5, "slippage_bps": 5})
    fee = FeeSpec.from_market("anything")
    assert fee.taker_bps == 2.5
    assert fee.maker_bps == 2.5
    assert fee.slippage_bps == 5.0


def test_feespec_maker_mirrors_taker_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    # taker_bps present, maker_bps absent -> maker mirrors taker (freqtrade single-fee).
    _patch_fees(monkeypatch, {"taker_bps": 7, "slippage_bps": 3})
    fee = FeeSpec.from_market("anything")
    assert fee.taker_bps == 7.0
    assert fee.maker_bps == 7.0


def test_feespec_explicit_zero_maker_is_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    # An explicit maker_bps of 0 (no rebate, no fee) must NOT fall back to taker.
    _patch_fees(monkeypatch, {"taker_bps": 1, "maker_bps": 0, "slippage_bps": 2})
    fee = FeeSpec.from_market("anything")
    assert fee.taker_bps == 1.0
    assert fee.maker_bps == 0.0


def test_taker_cost_is_taker_plus_slippage() -> None:
    model = ExecutionModel.from_market("crypto.spot")  # default style="taker"
    assert model.style == "taker"
    assert model.cost_bps() == 15.0  # 10 taker + 5 slippage


def test_fx_taker_cost() -> None:
    model = ExecutionModel.from_market("fx.spot")
    assert model.cost_bps() == 3.0  # 2 taker + 1 slippage


def test_maker_full_fill_cost_is_maker_bps_only() -> None:
    # A fully-filled passive order pays only the maker fee (no slippage / no taker).
    model = ExecutionModel.from_market("crypto.spot", style="maker", maker_fill_prob=1.0)
    assert model.cost_bps() == 10.0


def test_negative_maker_bps_yields_negative_cost_rebate() -> None:
    # Nautilus/hummingbot convention: a negative maker fee is a rebate, so a pure-maker
    # strategy can book a NEGATIVE effective cost (paid to provide liquidity).
    fee = FeeSpec(taker_bps=10.0, maker_bps=-2.5, slippage_bps=5.0)
    model = ExecutionModel(fee=fee, style="maker", maker_fill_prob=1.0)
    assert model.cost_bps() == -2.5
    assert model.cost_bps() < 0.0


def test_maker_partial_fill_no_chase_scales_rebate() -> None:
    # Without chasing, only the filled fraction trades; the rest is simply not traded.
    fee = FeeSpec(taker_bps=10.0, maker_bps=-2.5, slippage_bps=5.0)
    model = ExecutionModel(fee=fee, style="maker", maker_fill_prob=0.5, chase_unfilled=False)
    assert model.cost_bps() == pytest.approx(0.5 * -2.5)  # -1.25


def test_chase_unfilled_blends_taker_on_unfilled_fraction() -> None:
    # maker_fill_prob=0.5 -> half fills passively (maker_bps=10), half chased as taker
    # at taker_bps + slippage_bps = 15: 0.5*10 + 0.5*15 = 12.5.
    model = ExecutionModel.from_market(
        "crypto.spot", style="maker", maker_fill_prob=0.5, chase_unfilled=True
    )
    assert model.cost_bps() == pytest.approx(0.5 * 10.0 + 0.5 * 15.0)


def test_chase_makes_negative_rebate_less_negative() -> None:
    # Adverse-selection guard: chasing the unfilled remainder as taker erodes the rebate
    # edge, so a "free" negative-fee strategy can't be booked at full rebate.
    fee = FeeSpec(taker_bps=10.0, maker_bps=-2.5, slippage_bps=5.0)
    no_chase = ExecutionModel(fee=fee, style="maker", maker_fill_prob=0.5, chase_unfilled=False)
    chase = ExecutionModel(fee=fee, style="maker", maker_fill_prob=0.5, chase_unfilled=True)
    assert chase.cost_bps() > no_chase.cost_bps()


def test_from_market_passes_through_style_and_fill_params() -> None:
    model = ExecutionModel.from_market(
        "crypto.spot", style="maker", maker_fill_prob=0.8, chase_unfilled=True
    )
    assert model.style == "maker"
    assert model.maker_fill_prob == 0.8
    assert model.chase_unfilled is True
    assert isinstance(model.fee, FeeSpec)


def test_unknown_style_raises() -> None:
    model = ExecutionModel.from_market("crypto.spot", style="iceberg")
    with pytest.raises(ValueError, match="style"):
        model.cost_bps()
