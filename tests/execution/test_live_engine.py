from __future__ import annotations

from datetime import UTC, datetime, timedelta

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.execution.engine import LiveEngine, TickResult
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


def _engine(
    *, cash: float = 100_000.0, max_position_pct: float = 0.25, min_trade_notional: float = 0.0
) -> tuple[LiveEngine, PaperBroker]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=0.0)  # zero slippage = deterministic
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=max_position_pct, max_gross_exposure=2.0)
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


def _throttled_engine() -> LiveEngine:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    risk = RiskManager(
        max_position_pct=0.25,
        max_gross_exposure=2.0,
        max_orders_per_window=1,
        rate_window_sec=60.0,
    )
    return LiveEngine(BrokerRouter([broker]), risk)


def test_tick_forwards_injected_now_to_rate_throttle() -> None:
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)

    def replay() -> tuple[list[str], list[tuple[str, str]]]:
        engine = _throttled_engine()
        res = engine.tick({AAPL: 100.0, MSFT: 200.0}, {AAPL: 0.10, MSFT: 0.10}, now=t0)
        return (
            [str(o.symbol) for o in res.submitted],
            [(str(o.symbol), reason) for o, reason in res.blocked],
        )

    first, second = replay(), replay()
    # 1-per-60s window: AAPL (sorted first) consumes the quota, MSFT is throttled —
    # and two replays with the same injected clock agree bit for bit.
    assert first == second
    assert first[0] == [str(AAPL)]
    assert [sym for sym, _ in first[1]] == [str(MSFT)]
    assert "rate limit" in first[1][0][1]


def test_tick_injected_now_slides_rate_window() -> None:
    t0 = datetime(2026, 7, 11, 9, 30, tzinfo=UTC)
    engine = _throttled_engine()
    res0 = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, now=t0)
    assert len(res0.submitted) == 1
    # Same instant: quota already consumed, the next order is throttled.
    res1 = engine.tick({MSFT: 200.0, AAPL: 100.0}, {AAPL: 0.10, MSFT: 0.10}, now=t0)
    assert [sym for sym, _ in [(str(o.symbol), r) for o, r in res1.blocked]] == [str(MSFT)]
    # One window later the quota has slid free — no wall clock involved.
    res2 = engine.tick(
        {MSFT: 200.0, AAPL: 100.0}, {AAPL: 0.10, MSFT: 0.10}, now=t0 + timedelta(seconds=60)
    )
    assert [str(o.symbol) for o in res2.submitted] == [str(MSFT)]
    assert res2.blocked == []


def test_locked_symbol_cannot_increase_existing_position() -> None:
    engine, _broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.20}, locked={str(AAPL)})  # would add -> blocked
    assert res.submitted == []
    assert str(AAPL) in res.locked
