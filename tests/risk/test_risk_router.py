"""Extra coverage for execution/risk.py and execution/router.py edge cases."""

from __future__ import annotations

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter


def _o(sym: Symbol, side: OrderSide, qty: float) -> Order:
    return Order(client_id="t", symbol=sym, side=side, type=OrderType.MARKET, qty=qty)


def test_risk_blocks_blacklisted() -> None:
    rm = RiskManager(symbol_blacklist=("us.stock.GME",))
    acc = Account(cash=10_000, equity=10_000)
    check = rm.check(_o(Symbol.parse("us.stock.GME"), OrderSide.BUY, 1), acc, 50.0)
    assert not check.ok
    assert "blacklist" in check.reason


def test_risk_zero_equity_blocked() -> None:
    rm = RiskManager()
    acc = Account(cash=0, equity=0)
    check = rm.check(_o(Symbol.parse("us.stock.AAPL"), OrderSide.BUY, 1), acc, 100)
    assert not check.ok


def test_sell_opening_a_short_is_capped_by_max_position_pct() -> None:
    # qs-243k: rewritten from `test_risk_allows_sell_without_exposure_check`,
    # which pinned the OPPOSITE (buggy) behavior — a SELL from flat (= opening a
    # naked short) used to bypass max_position_pct/max_gross_exposure entirely
    # because the gate was `order.side == OrderSide.BUY`. That let short
    # notional through completely uncapped under the default papertrack config.
    # This test now pins the fix: a SELL that OPENS new exposure is capped
    # exactly like a BUY that opens new exposure.
    rm = RiskManager(max_position_pct=0.01)
    acc = Account(cash=10_000, equity=10_000)
    check = rm.check(_o(Symbol.parse("us.stock.AAPL"), OrderSide.SELL, 10), acc, 100)
    assert not check.ok
    assert "single-trade notional" in check.reason


def test_sell_reducing_a_long_still_bypasses_max_position_pct() -> None:
    # qs-5hjo's reduce-only exemption must survive qs-243k's tightening: a SELL
    # that shrinks an existing long is an exit, not new exposure, so it stays
    # exempt even when its notional would blow a tiny cap.
    rm = RiskManager(max_position_pct=0.01)
    held = Position(
        symbol=Symbol.parse("us.stock.AAPL"), qty=100.0, avg_price=100.0, market_price=100.0
    )
    acc = Account(cash=0, equity=10_000, positions=[held])
    check = rm.check(_o(Symbol.parse("us.stock.AAPL"), OrderSide.SELL, 10), acc, 100)
    assert check.ok


def test_router_raises_on_unknown_market() -> None:
    b = PaperBroker()
    b.supported_markets = ("us.stock",)  # type: ignore[misc]
    r = BrokerRouter([b])
    import pytest

    with pytest.raises(LookupError):
        r.for_symbol(Symbol.parse("crypto.spot.BTC/USDT"))


def test_router_requires_at_least_one_broker() -> None:
    import pytest

    with pytest.raises(ValueError):
        BrokerRouter([])


def test_router_aggregates_accounts() -> None:
    b1 = PaperBroker(initial_cash=5_000)
    b1.supported_markets = ("us.stock",)  # type: ignore[misc]
    b2 = PaperBroker(initial_cash=3_000)
    b2.supported_markets = ("crypto.spot",)  # type: ignore[misc]
    r = BrokerRouter([b1, b2])
    acc = r.account()
    assert acc.cash == 8_000
    assert acc.equity == 8_000
