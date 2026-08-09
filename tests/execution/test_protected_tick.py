"""Production protected-tick protocol (qs-1yp.16).

Every production tick must: manager.update → locked_symbols → engine.tick(..., locked=).
Hermetic: PaperBroker only, no network / Trade DB (Trade DB stays qs-1yp.3).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.protections import (
    MaxDrawdownStop,
    ProtectionContext,
    ProtectionManager,
    protected_tick,
)
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _t(day: int) -> datetime:
    return datetime(2020, 1, day, tzinfo=UTC)


def _engine(cash: float = 100_000.0) -> tuple[LiveEngine, PaperBroker]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.50, max_gross_exposure=2.0)
    return LiveEngine(router, risk, min_trade_notional=0.0, clearance=_CLEARANCE), broker


def test_protected_tick_update_then_locked_then_tick_blocks_entry() -> None:
    """Outer schedule contract: update → locked → tick(..., locked=) blocks buys."""
    engine, broker = _engine()
    mgr = ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=10), lock=timedelta(days=3))]
    )
    # Peak 110 → 99 is ~10% DD → lock.
    eq = pd.Series([100.0, 110.0, 99.0], index=[_t(1), _t(2), _t(3)])
    ctx = ProtectionContext(now=_t(3), equity=eq)

    res = protected_tick(
        engine,
        mgr,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.10},
        ctx=ctx,
        candidates=[str(AAPL)],
    )

    assert res.submitted == []
    assert str(AAPL) in res.locked
    assert broker.positions() == []
    assert mgr.is_locked(str(AAPL), _t(3))


def test_max_drawdown_stop_e2e_locked_still_allows_sells() -> None:
    """MaxDrawdownStop e2e: after lock, new entries blocked; reductions/exits still submit."""
    engine, broker = _engine()
    mgr = ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.08, lookback=timedelta(days=30), lock=timedelta(days=5))]
    )

    # Open while unlocked (flat equity — no breach).
    eq_ok = pd.Series([100_000.0, 100_000.0], index=[_t(1), _t(2)])
    open_res = protected_tick(
        engine,
        mgr,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.10},
        ctx=ProtectionContext(now=_t(2), equity=eq_ok),
        candidates=[str(AAPL), str(MSFT)],
    )
    assert len(open_res.submitted) == 1
    assert open_res.submitted[0].side is OrderSide.BUY
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 100.0

    # Equity breaches MaxDrawdownStop → global lock; increasing blocked, sell allowed.
    eq_dd = pd.Series(
        [100_000.0, 110_000.0, 99_000.0],
        index=[_t(1), _t(2), _t(3)],
    )
    blocked = protected_tick(
        engine,
        mgr,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.20},  # would increase
        ctx=ProtectionContext(now=_t(3), equity=eq_dd),
        candidates=[str(AAPL)],
    )
    assert blocked.submitted == []
    assert str(AAPL) in blocked.locked

    sell = protected_tick(
        engine,
        mgr,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.0},  # full exit
        ctx=ProtectionContext(now=_t(3), equity=eq_dd),
        candidates=[str(AAPL)],
    )
    assert len(sell.submitted) == 1
    assert sell.submitted[0].side is OrderSide.SELL
    assert str(AAPL) not in sell.locked
    assert broker.positions() == []


def test_protected_tick_without_manager_is_plain_tick() -> None:
    engine, broker = _engine()
    res = protected_tick(
        engine,
        None,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.10},
    )
    assert len(res.submitted) == 1
    assert broker.positions()


def test_protected_tick_forwards_scenario_and_fee_bps_to_engine() -> None:
    """qs-jl1: protected_tick must not drop qs-6b3's cost enforcement — a caller
    routing through the protection wrapper still gets the measured cost (or an
    explicit override), never a silent bypass back to zero-cost."""
    engine, broker = _engine()
    protected_tick(
        engine,
        None,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.10},
        fee_bps=0.0,
    )
    # explicit fee_bps=0.0 -> no cost charged, exact notional
    assert broker.account().cash == 100_000.0 - 100.0 * 100.0

    engine2, broker2 = _engine()
    protected_tick(
        engine2,
        None,
        marks={AAPL: 100.0},
        target_weights={AAPL: 0.10},
    )
    # default (fee_bps=None) -> real measured us.stock cost is charged
    assert broker2.account().cash < 100_000.0 - 100.0 * 100.0
