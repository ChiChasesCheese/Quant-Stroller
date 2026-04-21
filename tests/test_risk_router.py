"""Extra coverage for execution/risk.py and execution/router.py edge cases."""

from __future__ import annotations

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType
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


def test_risk_allows_sell_without_exposure_check() -> None:
    # Sell orders shouldn't be blocked by gross-exposure ceiling.
    rm = RiskManager(max_position_pct=0.01)
    acc = Account(cash=10_000, equity=10_000)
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
