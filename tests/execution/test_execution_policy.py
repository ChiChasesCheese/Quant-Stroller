"""execution.policy — Strategy↔Broker seam for taker vs post-only maker.

Honest queue-risk e2e needs the limit-order non-fill path (qs-m7l). This module
only declares intent + maps to the research cost model; it must not pretend fills
are simulated.
"""

from __future__ import annotations

import pytest

from quant.backtest.execution import ExecutionModel
from quant.core.symbols import Symbol
from quant.core.types import OrderSide, OrderType
from quant.execution.policy import ExecutionPolicy


def test_taker_policy_plans_market_order() -> None:
    pol = ExecutionPolicy(style="taker")
    intent = pol.plan_order(
        client_id="c1",
        symbol=Symbol.parse("crypto.perp.BTC/USDT:USDT"),
        side=OrderSide.BUY,
        qty=0.1,
        ref_price=50_000.0,
    )
    assert intent.type == OrderType.MARKET
    assert intent.limit_price is None
    assert intent.post_only is False
    assert pol.requires_fill_simulation() is False


def test_post_only_plans_limit_with_post_only_flag() -> None:
    pol = ExecutionPolicy(style="post_only", limit_offset_bps=0.0)
    intent = pol.plan_order(
        client_id="c1",
        symbol=Symbol.parse("crypto.perp.BTC/USDT:USDT"),
        side=OrderSide.BUY,
        qty=0.1,
        ref_price=50_000.0,
    )
    assert intent.type == OrderType.LIMIT
    assert intent.limit_price == pytest.approx(50_000.0)
    assert intent.post_only is True
    assert pol.requires_fill_simulation() is True


def test_maker_also_requires_fill_simulation() -> None:
    pol = ExecutionPolicy(style="maker")
    assert pol.requires_fill_simulation() is True
    intent = pol.plan_order(
        client_id="c1",
        symbol=Symbol.parse("crypto.spot.BTC/USDT"),
        side=OrderSide.SELL,
        qty=1.0,
        ref_price=100.0,
    )
    assert intent.type == OrderType.LIMIT
    assert intent.post_only is False


def test_buy_limit_offset_improves_price() -> None:
    # Positive offset_bps = more aggressive join (buy higher / sell lower).
    pol = ExecutionPolicy(style="post_only", limit_offset_bps=10.0)  # 10 bps
    intent = pol.plan_order(
        client_id="c1",
        symbol=Symbol.parse("crypto.perp.BTC/USDT:USDT"),
        side=OrderSide.BUY,
        qty=1.0,
        ref_price=10_000.0,
    )
    assert intent.limit_price == pytest.approx(10_010.0)


def test_sell_limit_offset_improves_price() -> None:
    pol = ExecutionPolicy(style="post_only", limit_offset_bps=10.0)
    intent = pol.plan_order(
        client_id="c1",
        symbol=Symbol.parse("crypto.perp.BTC/USDT:USDT"),
        side=OrderSide.SELL,
        qty=1.0,
        ref_price=10_000.0,
    )
    assert intent.limit_price == pytest.approx(9_990.0)


def test_to_execution_model_maps_post_only_to_maker_style() -> None:
    pol = ExecutionPolicy(style="post_only", maker_fill_prob=0.7, chase_unfilled=True)
    model = pol.to_execution_model("crypto.perp")
    assert isinstance(model, ExecutionModel)
    assert model.style == "maker"
    assert model.maker_fill_prob == 0.7
    assert model.chase_unfilled is True
    # Deprecated alias kept for one in-tree release.
    assert pol.to_cost_model("crypto.perp").style == "maker"


def test_crypto_perp_post_only_saves_about_eight_bps() -> None:
    # crypto.perp: taker 5 + slip 5 = 10; maker 2 → savings 8 bps/side (ticket claim).
    pol = ExecutionPolicy(style="post_only")
    assert pol.savings_bps("crypto.perp") == pytest.approx(8.0)


def test_unknown_style_rejected() -> None:
    with pytest.raises(ValueError, match="style"):
        ExecutionPolicy(style="iceberg")  # type: ignore[arg-type]


def test_plan_order_to_order_carries_post_only() -> None:
    pol = ExecutionPolicy(style="post_only")
    order = pol.plan_order(
        client_id="c1",
        symbol=Symbol.parse("crypto.perp.BTC/USDT:USDT"),
        side=OrderSide.BUY,
        qty=0.2,
        ref_price=1_000.0,
    ).to_order()
    assert order.post_only is True
    assert order.type == OrderType.LIMIT
    assert order.limit_price == pytest.approx(1_000.0)
