from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType
from quant.execution.engine import LiveEngine, TickResult
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _engine(
    *,
    cash: float = 100_000.0,
    max_position_pct: float = 0.25,
    min_trade_notional: float = 0.0,
    max_orders_per_window: int | None = None,
    rate_window_sec: float = 60.0,
) -> tuple[LiveEngine, PaperBroker]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=0.0)  # zero slippage = deterministic
    router = BrokerRouter([broker])
    risk = RiskManager(
        max_position_pct=max_position_pct,
        max_gross_exposure=2.0,
        max_orders_per_window=max_orders_per_window,
        rate_window_sec=rate_window_sec,
    )
    engine = LiveEngine(router, risk, min_trade_notional=min_trade_notional)
    return engine, broker


def test_tick_opens_target_weight_position() -> None:
    engine, broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})

    assert isinstance(res, TickResult)
    assert res.equity == 100_000.0
    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.side == OrderSide.BUY
    # 0.10 * 100k / 100 = 100 shares
    assert o.qty == 100.0
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 100.0


def test_tick_rebalances_existing_position_down() -> None:
    engine, broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.05})  # target 50 shares -> sell 50

    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.side == OrderSide.SELL
    assert o.qty == 50.0
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 50.0


def test_tick_liquidates_symbol_dropped_from_target() -> None:
    engine, broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {})  # no target -> liquidate

    assert len(res.submitted) == 1
    assert res.submitted[0].side == OrderSide.SELL
    assert res.submitted[0].qty == 100.0
    assert broker.positions() == []


def test_risk_block_prevents_submit() -> None:
    engine, broker = _engine(max_position_pct=0.10)
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.50})  # 50% > 10% cap

    assert res.submitted == []
    assert len(res.blocked) == 1
    _order, reason = res.blocked[0]
    assert "notional" in reason
    assert broker.positions() == []


def test_tick_passes_fixed_now_to_risk_rate_throttle() -> None:
    engine, broker = _engine(max_orders_per_window=1)
    t0 = datetime(2000, 1, 3, 9, 30, tzinfo=UTC)
    seed = Order(
        client_id="seed",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=1.0,
    )
    assert engine.risk.check(seed, Account(cash=100_000.0, equity=100_000.0), 100.0, now=t0).ok

    res = engine.tick({AAPL: 100.0}, {AAPL: 0.01}, now=t0 + timedelta(seconds=30))

    assert res.submitted == []
    assert len(res.blocked) == 1
    _order, reason = res.blocked[0]
    assert "rate" in reason
    assert broker.positions() == []


def test_rebalance_band_skips_small_delta() -> None:
    engine, broker = _engine(min_trade_notional=2_000.0)
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.099})  # target 99 -> delta 1 share = $100 < band

    assert res.submitted == []
    assert str(AAPL) in res.skipped
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 100.0


def test_zero_target_with_no_position_is_noop() -> None:
    engine, broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.0})
    assert res.submitted == []
    assert broker.positions() == []


def test_multi_symbol_tick_is_deterministically_ordered() -> None:
    engine, _broker = _engine()
    res = engine.tick({AAPL: 100.0, MSFT: 200.0}, {AAPL: 0.10, MSFT: 0.10})
    # both opened; order list sorted by symbol string for stable replay
    syms = [str(o.symbol) for o in res.submitted]
    assert syms == sorted(syms)
    assert len(res.submitted) == 2


def test_skips_symbol_without_a_mark() -> None:
    engine, _broker = _engine()
    # target references MSFT but no mark provided and no held position -> cannot value -> skip
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10, MSFT: 0.10})
    assert len(res.submitted) == 1
    assert str(MSFT) in res.skipped


def test_locked_symbol_blocks_new_entry() -> None:
    engine, broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, locked={str(AAPL)})
    assert res.submitted == []
    assert str(AAPL) in res.locked
    assert broker.positions() == []


def test_locked_symbol_still_allows_reduction_and_exit() -> None:
    engine, broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # open 100 shares (not locked yet)
    # now locked: a reduction to 0.05 is still allowed (exit path), not blocked
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.05}, locked={str(AAPL)})
    assert len(res.submitted) == 1
    assert res.submitted[0].side == OrderSide.SELL
    assert str(AAPL) not in res.locked
    # and a full liquidation is allowed too
    res2 = engine.tick({AAPL: 100.0}, {}, locked={str(AAPL)})
    assert len(res2.submitted) == 1
    assert broker.positions() == []


def test_locked_symbol_cannot_increase_existing_position() -> None:
    engine, _broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.20}, locked={str(AAPL)})  # would add -> blocked
    assert res.submitted == []
    assert str(AAPL) in res.locked


def test_tick_optional_taker_policy_plans_market() -> None:
    """ExecutionPolicy seam: taker style still submits MARKET (legacy-compatible)."""
    from quant.execution.policy import ExecutionPolicy

    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, policy=ExecutionPolicy(style="taker"))
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert len(res.submitted) == 1
    assert res.submitted[0].type == OrderType.MARKET
    assert res.submitted[0].qty == 100.0
    # qs-lop three-price contract must survive the policy path: decision price
    # stamped on the planned order, so the TCA fill is still produced.
    assert res.submitted[0].decision_price == pytest.approx(100.0)
    assert len(res.fills) == 1
    assert res.fills[0].decision_price == pytest.approx(100.0)


def test_tick_maker_policy_plans_limit_in_flight() -> None:
    """Maker policy → LIMIT enters SUBMITTED (qs-8ps in-flight); no silent fill,
    decision price still stamped for TCA when it eventually fills."""
    from quant.core.types import OrderStatus
    from quant.execution.policy import ExecutionPolicy

    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, policy=ExecutionPolicy(style="post_only"))
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.type == OrderType.LIMIT
    assert o.post_only is True
    assert o.status == OrderStatus.SUBMITTED  # awaiting ack; caller owns acknowledge
    assert o.decision_price == pytest.approx(100.0)
    assert res.fills == []  # honest: no fill claimed while in-flight
