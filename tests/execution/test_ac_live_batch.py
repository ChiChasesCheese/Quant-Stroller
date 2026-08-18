"""Tests-as-spec: Almgren-Chriss schedule → LiveEngine multi-tick child orders.

Distinct from qs-lop (TCA three-price fill → cost_profiles). This wires the orphan
``optimal_execution_trajectory`` API into LiveEngine so a large |delta| is sliced
across ticks; child qtys sum to the parent delta; risk-neutral ≈ TWAP.

Every ``tick(...)`` passes ``fee_bps=0.0`` (qs-6b3): a real measured cost shrinks
equity tick-over-tick, which would shift the lot-rounded ``target_qty`` recompute
between AC ticks and could reopen a stray residual after the schedule drains —
this file's cost model is the slicing math, isolated from cost accounting."""

from __future__ import annotations

import numpy as np

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import AcBatchConfig, LiveEngine
from quant.execution.optimal_execution import optimal_execution_trajectory
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

AAPL = Symbol.parse("us.stock.AAPL")


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _engine(
    *,
    cash: float = 1_000_000.0,
    ac: AcBatchConfig | None = None,
    max_position_pct: float = 1.0,
) -> tuple[LiveEngine, PaperBroker]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=max_position_pct, max_gross_exposure=2.0)
    return LiveEngine(router, risk, ac_batch=ac, clearance=_CLEARANCE), broker


def _twap_ac(*, n_periods: int = 5, large_notional: float = 1_000.0) -> AcBatchConfig:
    # risk_aversion=0 → TWAP equal slices (see optimal_execution tests-as-spec)
    return AcBatchConfig(
        large_notional=large_notional,
        n_periods=n_periods,
        volatility=0.02,
        temporary_impact=1e-6,
        risk_aversion=0.0,
    )


def test_small_delta_still_single_order() -> None:
    engine, broker = _engine(ac=_twap_ac(large_notional=50_000.0))
    # 10 shares * $100 = $1k << $50k threshold → dump in one tick
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.001}, fee_bps=0.0)  # 0.001 * 1M / 100 = 10

    assert len(res.submitted) == 1
    assert res.submitted[0].qty == 10.0
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 10.0


def test_large_delta_emits_first_ac_child_only() -> None:
    engine, _broker = _engine(ac=_twap_ac(n_periods=5, large_notional=1_000.0))
    # target 1000 shares @ $100 = $100k notional >> threshold
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, fee_bps=0.0)

    assert len(res.submitted) == 1
    assert res.submitted[0].side == OrderSide.BUY
    assert abs(res.submitted[0].qty - 200.0) < 1e-9  # TWAP: 1000 / 5


def test_multi_tick_children_sum_to_parent_delta() -> None:
    engine, broker = _engine(ac=_twap_ac(n_periods=5, large_notional=1_000.0))
    parent_delta = 1000.0
    marks, weights = {AAPL: 100.0}, {AAPL: 0.10}

    qtys: list[float] = []
    for _ in range(5):
        res = engine.tick(marks, weights, fee_bps=0.0)
        assert len(res.submitted) == 1
        qtys.append(res.submitted[0].qty)

    assert abs(sum(qtys) - parent_delta) < 1e-9
    assert np.allclose(qtys, [200.0] * 5)
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert abs(pos[str(AAPL)] - parent_delta) < 1e-9

    # schedule drained — further tick with same target is a no-op
    res = engine.tick(marks, weights, fee_bps=0.0)
    assert res.submitted == []


def test_risk_neutral_children_match_ac_twap_schedule() -> None:
    n = 4
    ac = _twap_ac(n_periods=n, large_notional=500.0)
    engine, _broker = _engine(ac=ac)
    total = 800.0  # weight 0.08 * 1M / 100
    sched = optimal_execution_trajectory(
        total,
        n_periods=n,
        volatility=ac.volatility,
        temporary_impact=ac.temporary_impact,
        risk_aversion=0.0,
    )
    assert np.allclose(sched.trades, total / n)

    child_qtys = [
        engine.tick({AAPL: 100.0}, {AAPL: 0.08}, fee_bps=0.0).submitted[0].qty for _ in range(n)
    ]
    assert np.allclose(child_qtys, sched.trades)


def test_risk_averse_front_loads_first_child() -> None:
    ac = AcBatchConfig(
        large_notional=1_000.0,
        n_periods=5,
        volatility=0.05,
        temporary_impact=1e-7,
        risk_aversion=2.0,
    )
    engine, _broker = _engine(ac=ac)
    total = 1000.0
    sched = optimal_execution_trajectory(
        total,
        n_periods=5,
        volatility=ac.volatility,
        temporary_impact=ac.temporary_impact,
        risk_aversion=ac.risk_aversion,
    )
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, fee_bps=0.0)
    assert len(res.submitted) == 1
    assert abs(res.submitted[0].qty - float(sched.trades[0])) < 1e-9
    assert res.submitted[0].qty > total / 5  # front-loaded vs TWAP


def test_sell_liquidation_batches_across_ticks() -> None:
    broker = PaperBroker(initial_cash=1_000_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=1.0, max_gross_exposure=2.0)
    # seed 400 shares without batching
    LiveEngine(router, risk, ac_batch=None, clearance=_CLEARANCE).tick(
        {AAPL: 100.0}, {AAPL: 0.04}, fee_bps=0.0
    )
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 400.0

    engine = LiveEngine(
        router, risk, ac_batch=_twap_ac(n_periods=4, large_notional=1_000.0), clearance=_CLEARANCE
    )
    qtys: list[float] = []
    for _ in range(4):
        res = engine.tick({AAPL: 100.0}, {}, fee_bps=0.0)  # liquidate
        assert len(res.submitted) == 1
        assert res.submitted[0].side == OrderSide.SELL
        qtys.append(res.submitted[0].qty)

    assert abs(sum(qtys) - 400.0) < 1e-9
    assert np.allclose(qtys, [100.0] * 4)
    assert broker.positions() == []


def test_paper_e2e_ac_batch_reaches_target_weight() -> None:
    """Hermetic paper path: large rebalance completes via AC children over ticks."""
    engine, broker = _engine(ac=_twap_ac(n_periods=5, large_notional=5_000.0))
    marks = {AAPL: 50.0}
    # 0.20 * 1M / 50 = 4000 shares; notional $200k >> threshold
    weights = {AAPL: 0.20}

    submitted_total = 0.0
    for _ in range(5):
        res = engine.tick(marks, weights, fee_bps=0.0)
        assert len(res.submitted) == 1
        submitted_total += res.submitted[0].qty

    assert abs(submitted_total - 4000.0) < 1e-9
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert abs(pos[str(AAPL)] - 4000.0) < 1e-9
    # equity mark-to-market still ~1M (zero slippage)
    assert abs(broker.account().equity - 1_000_000.0) < 1e-6


def test_without_ac_config_dumps_full_delta() -> None:
    engine, broker = _engine(ac=None)
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, fee_bps=0.0)
    assert len(res.submitted) == 1
    assert res.submitted[0].qty == 1000.0
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 1000.0


def test_min_trade_notional_bands_the_residual_not_each_ac_slice() -> None:
    """Regression: the rebalance band must gate the *overall* rebalance need.

    Before the fix, ``min_trade_notional`` was checked against each individual
    AC child's notional. With a big-enough parent delta sliced into small-enough
    children, every single child could fall under the band and get silently
    dropped forever — the schedule would never complete even though the total
    rebalance need was well above the band. Gating on the residual instead means
    a legitimately large (and intentionally sliced) trade still executes.
    """
    broker = PaperBroker(initial_cash=1_000_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=1.0, max_gross_exposure=2.0)
    ac = _twap_ac(n_periods=5, large_notional=1_000.0)
    # mark=10 -> parent notional = 1000 shares * 10 = 10_000; each TWAP child is
    # 200 shares * 10 = 2_000 notional. Band sits strictly between the two.
    engine = LiveEngine(router, risk, ac_batch=ac, min_trade_notional=2_500.0, clearance=_CLEARANCE)

    qtys: list[float] = []
    for _ in range(5):
        res = engine.tick({AAPL: 10.0}, {AAPL: 0.01}, fee_bps=0.0)  # 0.01 * 1M / 10 = 1000 shares
        assert len(res.submitted) == 1, "each per-slice notional (2_000) is under the 2_500 band"
        qtys.append(res.submitted[0].qty)

    assert abs(sum(qtys) - 1000.0) < 1e-9
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 1000.0
