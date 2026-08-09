"""LiveHeartbeat — outer while/cron loop around LiveEngine.tick + TradeDB.

Hermetic paper e2e: one reconcile tick → PaperBroker fill → TradeDB row.
Does not invent a second OMS — only wraps LiveEngine + BrokerRouter.
"""

from __future__ import annotations

from pathlib import Path

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.heartbeat import LiveHeartbeat
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB

AAPL = Symbol.parse("us.stock.AAPL")


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _heartbeat(tmp_path: Path) -> tuple[LiveHeartbeat, PaperBroker, TradeDB]:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, min_trade_notional=0.0, clearance=_CLEARANCE)
    db = TradeDB(tmp_path / "trades.db")
    return LiveHeartbeat(engine, db), broker, db


def test_run_once_paper_e2e_persists_one_fill(tmp_path: Path) -> None:
    hb, broker, db = _heartbeat(tmp_path)

    result = hb.run_once({AAPL: 100.0}, {AAPL: 0.10})

    assert len(result.submitted) == 1
    assert result.submitted[0].side == OrderSide.BUY
    assert result.submitted[0].qty == 100.0
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 100.0

    fills = db.fills()
    assert len(fills) == 1
    assert fills[0].qty == 100.0
    assert fills[0].price == 100.0
    assert fills[0].symbol == str(AAPL)
    assert len(db.orders()) == 1


def test_run_once_idempotent_replay_does_not_duplicate(tmp_path: Path) -> None:
    hb, _broker, db = _heartbeat(tmp_path)
    result = hb.run_once({AAPL: 100.0}, {AAPL: 0.10})
    # re-persist the same submitted orders (crash-recovery replay)
    for order in result.submitted:
        db.record(order)
    assert len(db.fills()) == 1
    assert len(db.orders()) == 1


def test_while_loop_runs_max_ticks_and_persists(tmp_path: Path) -> None:
    hb, broker, db = _heartbeat(tmp_path)
    marks = {AAPL: 100.0}
    # tick0 opens 10%; tick1+ hold same target → no new delta (band). fee_bps=0.0:
    # isolate the while-loop/idempotent-persist mechanics from cost drag — a real
    # measured fee shrinks equity tick-over-tick, which would otherwise reopen a
    # (tiny, correct) rebalancing delta on the "unchanged" target (qs-6b3).
    n = hb.run(
        marks_fn=lambda: marks,
        weights_fn=lambda: {AAPL: 0.10},
        interval_sec=0.0,
        max_ticks=3,
        fee_bps=0.0,
    )
    assert n == 3
    assert len(db.fills()) == 1  # only first tick submits
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 100.0
