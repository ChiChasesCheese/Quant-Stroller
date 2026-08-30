"""LiveHeartbeat — outer while/cron loop around LiveEngine.tick + TradeDB.

Hermetic paper e2e: one reconcile tick → PaperBroker fill → TradeDB row.
Does not invent a second OMS — only wraps LiveEngine + BrokerRouter.
"""

from __future__ import annotations

from datetime import UTC, datetime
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


# ------------------------------------------------ ProtectionManager on the heartbeat path


def _protected_heartbeat(
    tmp_path: Path, *, max_drawdown: float = 0.05
) -> tuple[LiveHeartbeat, PaperBroker, TradeDB]:
    from datetime import timedelta

    from quant.execution.protections import MaxDrawdownStop, ProtectionManager

    hb, broker, db = _heartbeat(tmp_path)
    hb.protections = ProtectionManager(
        [
            MaxDrawdownStop(
                max_drawdown=max_drawdown, lookback=timedelta(days=30), lock=timedelta(days=3)
            )
        ]
    )
    return hb, broker, db


def test_the_heartbeat_consults_the_protection_manager(tmp_path: Path) -> None:
    """qs-e1nu.8: this driver called ``engine.tick`` directly, so the one loop meant for a
    long-running live process was the one loop with no ``ProtectionManager`` in front of
    it — the same engine, less safe, purely as a function of which loop was driving it.
    papertrack (``track.py``) and daily both already went through ``protected_tick``.

    The drawdown history is real and persisted: ``TradeDB`` is where a cross-restart
    equity curve lives (qs-84th), so the heartbeat reads it rather than inventing one.
    """
    hb, broker, db = _protected_heartbeat(tmp_path)
    for day, equity in ((3, 100_000.0), (4, 110_000.0), (5, 80_000.0)):
        db.save_equity_point(datetime(2024, 6, day, 16, 0, tzinfo=UTC), equity)

    result = hb.run_once(
        {AAPL: 100.0}, {AAPL: 0.50}, now=datetime(2024, 6, 6, 16, 0, tzinfo=UTC), fee_bps=0.0
    )

    assert result.submitted == []
    assert str(AAPL) in result.locked
    assert broker.positions() == []


def test_an_exit_is_still_allowed_while_locked(tmp_path: Path) -> None:
    """The lock stops exposure INCREASING. A kill-switch that also trapped the position
    would be the opposite of a kill switch (qs-cyre)."""
    hb, broker, db = _protected_heartbeat(tmp_path)
    hb.run_once(
        {AAPL: 100.0}, {AAPL: 0.10}, now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC), fee_bps=0.0
    )
    assert broker.positions()
    for day, equity in ((4, 110_000.0), (5, 80_000.0)):
        db.save_equity_point(datetime(2024, 6, day, 16, 0, tzinfo=UTC), equity)

    result = hb.run_once(
        {AAPL: 100.0}, {AAPL: 0.0}, now=datetime(2024, 6, 6, 16, 0, tzinfo=UTC), fee_bps=0.0
    )

    assert len(result.submitted) == 1
    assert result.submitted[0].side == OrderSide.SELL
    assert broker.positions() == []


def test_the_protected_heartbeat_writes_the_history_it_reads(tmp_path: Path) -> None:
    """A manager whose curve nobody appends to is wired but inert — the exact shape
    qs-84th found on the book path. Each protected tick persists its post-tick equity."""
    hb, _broker, db = _protected_heartbeat(tmp_path)

    for day in (3, 4):
        hb.run_once(
            {AAPL: 100.0}, {AAPL: 0.10}, now=datetime(2024, 6, day, 16, 0, tzinfo=UTC), fee_bps=0.0
        )

    assert len(db.load_equity_curve()) == 2


def test_without_protections_the_heartbeat_writes_no_equity_curve(tmp_path: Path) -> None:
    """The default path's TradeDB contents stay byte-identical to the pre-qs-e1nu.8
    heartbeat: protections are opt-in, and so is the history they need."""
    hb, _broker, db = _heartbeat(tmp_path)

    hb.run_once({AAPL: 100.0}, {AAPL: 0.10}, fee_bps=0.0)

    assert db.load_equity_curve().empty


def test_a_caller_supplied_lock_survives_wiring_in_a_manager(tmp_path: Path) -> None:
    """``run(locked_fn=...)`` predates protections. Both sources exist to stop exposure
    increasing, so ``protected_tick`` unions them — neither can silently stop mattering."""
    hb, broker, _db = _protected_heartbeat(tmp_path)

    result = hb.run_once(
        {AAPL: 100.0},
        {AAPL: 0.10},
        locked={str(AAPL)},  # no drawdown history: this lock is the ONLY reason to block
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        fee_bps=0.0,
    )

    assert result.submitted == []
    assert broker.positions() == []
