"""Pre-trade risk gateway: fat-finger price band, order rate throttle,
per-symbol exit-door position limit. All checks sit in RiskManager.check,
before BrokerRouter — paper/live share the path.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.execution.risk import RiskManager

AAPL = Symbol.parse("us.stock.AAPL")


def _limit(side: OrderSide, qty: float, price: float) -> Order:
    return Order(
        client_id="t", symbol=AAPL, side=side, type=OrderType.LIMIT, qty=qty, limit_price=price
    )


def _acc(equity: float = 100_000) -> Account:
    return Account(cash=equity, equity=equity)


def test_limit_order_outside_price_band_rejected() -> None:
    rm = RiskManager(price_band_pct=0.10)
    check = rm.check(_limit(OrderSide.BUY, 1, 130.0), _acc(), mark_price=100.0)
    assert not check.ok
    assert "price band" in check.reason


def test_limit_order_inside_price_band_passes() -> None:
    rm = RiskManager(price_band_pct=0.10)
    assert rm.check(_limit(OrderSide.BUY, 1, 105.0), _acc(), mark_price=100.0).ok


def test_sell_limit_below_band_rejected() -> None:
    # fat-finger cuts both ways: a sell priced 30% under mark is as wrong as a buy above.
    rm = RiskManager(price_band_pct=0.10)
    assert not rm.check(_limit(OrderSide.SELL, 1, 70.0), _acc(), mark_price=100.0).ok


def test_market_order_not_subject_to_price_band() -> None:
    rm = RiskManager(price_band_pct=0.10)
    order = Order(client_id="t", symbol=AAPL, side=OrderSide.BUY, type=OrderType.MARKET, qty=1)
    assert rm.check(order, _acc(), mark_price=100.0).ok


def test_price_band_disabled_by_default() -> None:
    rm = RiskManager()
    assert rm.check(_limit(OrderSide.BUY, 1, 500.0), _acc(), mark_price=100.0).ok


def _mkt(qty: float = 1, side: OrderSide = OrderSide.BUY) -> Order:
    return Order(client_id="t", symbol=AAPL, side=side, type=OrderType.MARKET, qty=qty)


def test_third_order_in_window_rejected_when_max_two() -> None:
    rm = RiskManager(max_orders_per_window=2, rate_window_sec=60.0)
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)
    assert rm.check(_mkt(), _acc(), 100.0, now=t0).ok
    assert rm.check(_mkt(), _acc(), 100.0, now=t0 + timedelta(seconds=1)).ok
    check = rm.check(_mkt(), _acc(), 100.0, now=t0 + timedelta(seconds=2))
    assert not check.ok
    assert "rate" in check.reason


def test_rate_limit_recovers_after_window_slides() -> None:
    rm = RiskManager(max_orders_per_window=2, rate_window_sec=60.0)
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)
    rm.check(_mkt(), _acc(), 100.0, now=t0)
    rm.check(_mkt(), _acc(), 100.0, now=t0 + timedelta(seconds=1))
    assert rm.check(_mkt(), _acc(), 100.0, now=t0 + timedelta(seconds=61)).ok


def test_rejected_orders_do_not_consume_rate_quota() -> None:
    # throttle guards venue message rate: only approved submissions count.
    rm = RiskManager(max_orders_per_window=1, price_band_pct=0.10, rate_window_sec=60.0)
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)
    assert not rm.check(_limit(OrderSide.BUY, 1, 500.0), _acc(), 100.0, now=t0).ok
    assert rm.check(_mkt(), _acc(), 100.0, now=t0 + timedelta(seconds=1)).ok


def test_rate_limit_disabled_by_default() -> None:
    rm = RiskManager()
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)
    for i in range(50):
        assert rm.check(_mkt(), _acc(), 100.0, now=t0 + timedelta(seconds=i * 0.01)).ok


def _acc_with_pos(equity: float, qty: float, mark: float) -> Account:
    pos = Position(symbol=AAPL, qty=qty, avg_price=mark, market_price=mark)
    return Account(cash=equity - qty * mark, equity=equity, positions=[pos])


def test_buy_beyond_symbol_position_limit_rejected() -> None:
    # holding 15% already, buying 10% more busts a 20% per-symbol cap.
    rm = RiskManager(max_position_pct=0.5, max_symbol_position_pct=0.20)
    acc = _acc_with_pos(100_000, qty=150, mark=100.0)
    check = rm.check(_mkt(qty=100), acc, 100.0)
    assert not check.ok
    assert "position" in check.reason


def test_reducing_sell_on_over_limit_position_allowed() -> None:
    # already over the cap: reducing must always be allowed (exit door stays open).
    rm = RiskManager(max_symbol_position_pct=0.20)
    acc = _acc_with_pos(100_000, qty=300, mark=100.0)
    assert rm.check(_mkt(qty=100, side=OrderSide.SELL), acc, 100.0).ok


def test_sell_flipping_short_beyond_limit_rejected() -> None:
    # plugs the BUY-only bypass: selling 400 against a 100 long leaves -300 (30%).
    rm = RiskManager(max_symbol_position_pct=0.20)
    acc = _acc_with_pos(100_000, qty=100, mark=100.0)
    check = rm.check(_mkt(qty=400, side=OrderSide.SELL), acc, 100.0)
    assert not check.ok
    assert "position" in check.reason


def test_symbol_position_limit_disabled_by_default() -> None:
    rm = RiskManager(max_position_pct=1.0, max_gross_exposure=10.0)
    acc = _acc_with_pos(100_000, qty=500, mark=100.0)
    assert rm.check(_mkt(qty=400), acc, 100.0).ok


def test_daily_flow_risk_manager_has_gateway_enabled() -> None:
    # the flow's construction site opts into the three gateway checks
    # (paper/live share this path — the hard kill switch is on by default there).
    import inspect

    from quant.scheduler.flows import daily

    src = inspect.getsource(daily)
    assert "price_band_pct" in src
    assert "max_orders_per_window" in src
    assert "max_symbol_position_pct" in src
