"""Coverage gaps in quant.execution.risk / wallets (mirror tests/risk peers)."""

from __future__ import annotations

import pytest

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.execution.risk import RiskManager
from quant.execution.wallets import Wallets

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def test_buy_blocked_when_gross_exposure_would_exceed() -> None:
    # existing 80% gross + another 30% buy busts a 1.0 gross ceiling (notional alone is OK).
    rm = RiskManager(max_position_pct=0.50, max_gross_exposure=1.0)
    held = Position(symbol=AAPL, qty=800.0, avg_price=100.0, market_price=100.0)  # mv 80k
    acc = Account(cash=20_000.0, equity=100_000.0, positions=[held])
    order = Order(
        client_id="t",
        symbol=MSFT,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=300.0,  # 30k notional = 30% < 50% single-trade cap
    )
    check = rm.check(order, acc, mark_price=100.0)
    assert not check.ok
    assert "gross exposure" in check.reason


def test_covering_a_short_bypasses_the_single_trade_notional_cap() -> None:
    """A short sized when equity was healthy (e.g. weight * $450k) can become
    many times max_position_pct of equity after a drawdown shrinks it — the
    exact propshop failure mode the cap exists for. Before this fix, the
    covering BUY's notional (close to the position's ORIGINAL size) tripped
    the same single-trade cap and was rejected, trapping the position open
    while the loss kept compounding (found re-running cn_pead_neutral: its
    -1.0 INDEX short grew to ~10x max_position_pct of the shrunken equity and
    every covering attempt was refused for weeks). Covering must always pass,
    mirroring the exemption max_symbol_position_pct already has."""
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=1.5)
    # short 500 shares @ ~1200 (mv -600k) against a shrunken 3k equity account
    held = Position(symbol=AAPL, qty=-500.0, avg_price=1200.0, market_price=1300.0)
    acc = Account(cash=603_000.0, equity=3_000.0, positions=[held])
    cover = Order(client_id="t", symbol=AAPL, side=OrderSide.BUY, type=OrderType.MARKET, qty=500.0)
    check = rm.check(cover, acc, mark_price=1300.0)
    assert check.ok, check.reason

    # a FRESH long (not reducing anything) at the same notional is still capped
    fresh = Order(client_id="t", symbol=MSFT, side=OrderSide.BUY, type=OrderType.MARKET, qty=500.0)
    blocked = rm.check(fresh, acc, mark_price=1300.0)
    assert not blocked.ok
    assert "single-trade notional" in blocked.reason


def test_max_stake_ratio_clamps_short_weight_magnitude() -> None:
    # negative clamp path: |w| capped, sign preserved.
    w = Wallets(max_stake_ratio=0.15, tradable_balance_ratio=1.0)
    out = w.size_targets({AAPL: -0.30, MSFT: 0.10}, Account(cash=100_000.0, equity=100_000.0))
    assert out[AAPL] == pytest.approx(-0.15)
    assert out[MSFT] == pytest.approx(0.10)
