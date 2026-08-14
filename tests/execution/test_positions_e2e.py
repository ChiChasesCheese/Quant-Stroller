"""qs-lve.14 e2e — the closed loop that unblocks ``qs-av1``.

paper broker -> ``LiveEngine.tick`` / ``LiveHeartbeat.run_once`` (real fills,
real lot rounding, real measured cost) -> ``TradeDB`` journal -> resident
``PositionKeeper`` -> mark-to-market -> reconcile against the SAME paper broker
-> ledger event (clean AND broken) -> notification (broken only).

The break leg is deliberately produced the way reality produces it: an order
that reaches the venue WITHOUT going through our engine (a manual intervention,
an orphan fill from a dropped session). The keeper never saw it, so the venue
and our book genuinely disagree — exactly the failure a reconcile exists to
catch. Nothing here is mocked into breaking.

Hermetic: in-process ``PaperBroker``, on-disk ``TradeDB``/ledger under
``tmp_path``, zero network.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.heartbeat import LiveHeartbeat
from quant.execution.positions import (
    BreakKind,
    LivePositionMonitor,
    ReconcileStatus,
    ReconcileTolerance,
    load_reconcile_ledger,
)
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB
from quant.notify import Notification, NotificationManager

AAPL = Symbol.parse("us.stock.AAPL")
BTC = Symbol.parse("crypto.spot.BTC/USDT")

T0 = datetime(2026, 7, 26, 12, 0, tzinfo=UTC)
MARKS: dict[Symbol, float] = {AAPL: 100.0, BTC: 50_000.0}
WEIGHTS: dict[Symbol, float] = {AAPL: 0.20, BTC: 0.10}
# The paper broker keeps ONE currency-naive cash account, so the e2e pegs
# USDT->USD at parity; a non-parity rate would (correctly) surface as an equity
# break against that broker, which is a property of PaperBroker, not of us.
FX: dict[tuple[str, str], float] = {("USDT", "USD"): 1.0}


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


class RecordingSink:
    def __init__(self) -> None:
        self.events: list[Notification] = []

    def send(self, event: Notification) -> None:
        self.events.append(event)


def _stack(
    tmp_path: Path, *, sink: RecordingSink
) -> tuple[LiveHeartbeat, PaperBroker, TradeDB, LivePositionMonitor, Path]:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.5, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, clearance=_CLEARANCE)
    trade_db = TradeDB(tmp_path / "trades.db")
    heartbeat = LiveHeartbeat(engine=engine, trade_db=trade_db)
    ledger_root = tmp_path / "reconcile_ledger"
    monitor = LivePositionMonitor(
        broker=broker,
        marks_source=lambda: dict(MARKS),
        fx_source=FX,
        reporting_currency="USD",
        tolerance=ReconcileTolerance(),
        ledger_root=ledger_root,
        notifier=NotificationManager([sink]),
        book="e2e",
    )
    return heartbeat, broker, trade_db, monitor, ledger_root


def test_e2e_heartbeat_fills_reconcile_clean_and_land_in_the_ledger(tmp_path: Path) -> None:
    sink = RecordingSink()
    heartbeat, broker, trade_db, monitor, ledger_root = _stack(tmp_path, sink=sink)

    result = heartbeat.run_once(dict(MARKS), dict(WEIGHTS), now=T0)
    assert len(result.submitted) == 2
    assert result.blocked == []

    # the keeper folds the SAME fills the heartbeat journaled
    assert monitor.observe(result) == 2

    pnl = monitor.snapshot(now=T0)
    assert pnl.complete is True
    by_symbol = {s.symbol: s for s in pnl.by_symbol}
    assert by_symbol[str(AAPL)].qty == pytest.approx(200.0)  # 0.20 * 100k / 100
    assert by_symbol[str(BTC)].qty == pytest.approx(0.2)  # 0.10 * 100k / 50k
    assert by_symbol[str(BTC)].currency == "USDT"
    # entered at the mark (zero slippage) -> no unrealized move yet
    assert pnl.unrealized_pnl == pytest.approx(0.0, abs=1e-6)

    report = monitor.reconcile(now=T0)
    assert report.status is ReconcileStatus.CLEAN, report.summary()
    assert report.breaks == ()

    # clean runs are EVIDENCE: the ledger row exists
    df = load_reconcile_ledger(ledger_root)
    assert len(df) == 1
    assert df.iloc[0]["status"] == "clean"
    assert df.iloc[0]["book"] == "e2e"
    # ...and a clean run is silent on the alert channel
    assert sink.events == []

    # the journal is the durable twin of what we folded
    assert len(trade_db.fills()) == 2
    assert broker.account().equity == pytest.approx(report.broker_equity)


def test_e2e_replaying_the_journal_after_a_restart_does_not_double_count(
    tmp_path: Path,
) -> None:
    sink = RecordingSink()
    heartbeat, _broker, trade_db, monitor, _root = _stack(tmp_path, sink=sink)
    result = heartbeat.run_once(dict(MARKS), dict(WEIGHTS), now=T0)
    monitor.observe(result)

    before = {s.symbol: s.qty for s in monitor.snapshot(now=T0).by_symbol}
    # a crash-restart re-reads the whole TradeDB journal on top of live state
    assert monitor.observe_trade_db(trade_db) == 0
    assert monitor.observe(result) == 0
    after = {s.symbol: s.qty for s in monitor.snapshot(now=T0).by_symbol}
    assert before == after
    assert monitor.reconcile(now=T0).status is ReconcileStatus.CLEAN


def test_e2e_cold_start_rebuilds_positions_from_the_trade_db_alone(tmp_path: Path) -> None:
    """A fresh process with no in-memory state recovers the book from the journal
    and still reconciles clean against the venue."""
    sink = RecordingSink()
    heartbeat, broker, trade_db, _monitor, _root = _stack(tmp_path, sink=sink)
    heartbeat.run_once(dict(MARKS), dict(WEIGHTS), now=T0)

    cold = LivePositionMonitor(
        broker=broker,
        marks_source=lambda: dict(MARKS),
        fx_source=FX,
        book="e2e-cold",
    )
    assert cold.observe_trade_db(trade_db) == 2
    assert cold.reconcile(now=T0).status is ReconcileStatus.CLEAN


def test_e2e_orphan_venue_fill_breaks_loudly_and_alerts(tmp_path: Path) -> None:
    sink = RecordingSink()
    heartbeat, broker, _trade_db, monitor, ledger_root = _stack(tmp_path, sink=sink)
    monitor.observe(heartbeat.run_once(dict(MARKS), dict(WEIGHTS), now=T0))
    assert monitor.reconcile(now=T0).status is ReconcileStatus.CLEAN
    assert sink.events == []

    # an order that reached the venue WITHOUT passing through our engine
    orphan = broker.market_buy(AAPL, 25.0, client_id="manual-intervention-1")
    assert orphan.filled_qty == 25.0

    report = monitor.reconcile(now=T0)
    assert report.status is ReconcileStatus.BREAK
    kinds = {b.kind for b in report.breaks}
    assert BreakKind.QUANTITY in kinds
    qty_break = next(b for b in report.breaks if b.kind is BreakKind.QUANTITY)
    assert qty_break.symbol == str(AAPL)
    assert qty_break.expected == pytest.approx(200.0)
    assert qty_break.realized == pytest.approx(225.0)

    # the break is ALSO in the ledger (both runs recorded), and it alerted once
    df = load_reconcile_ledger(ledger_root).sort_values("ts")
    assert list(df["status"]) == ["clean", "break"]
    assert len(sink.events) == 1
    assert sink.events[0].data["status"] == "break"
    assert "quantity" in str(sink.events[0].data["break_kinds"])


def test_e2e_missing_fx_refuses_to_report_a_book_total(tmp_path: Path) -> None:
    """Same loop, no FX source: the USDT sleeve must not be summed into USD."""
    sink = RecordingSink()
    heartbeat, broker, _trade_db, _monitor, _root = _stack(tmp_path, sink=sink)
    result = heartbeat.run_once(dict(MARKS), dict(WEIGHTS), now=T0)

    no_fx = LivePositionMonitor(
        broker=broker,
        marks_source=lambda: dict(MARKS),
        fx_source=None,
        reporting_currency="USD",
        book="e2e-nofx",
    )
    no_fx.observe(result)

    pnl = no_fx.snapshot(now=T0)
    assert pnl.market_value is None
    assert "USDT" in pnl.missing_fx
    assert {c.currency for c in pnl.by_currency} == {"USD", "USDT"}

    report = no_fx.reconcile(now=T0)
    assert BreakKind.MISSING_FX in {b.kind for b in report.breaks}


def test_e2e_missing_mark_is_reported_not_silently_valued_at_cost(tmp_path: Path) -> None:
    sink = RecordingSink()
    heartbeat, broker, _trade_db, _monitor, _root = _stack(tmp_path, sink=sink)
    result = heartbeat.run_once(dict(MARKS), dict(WEIGHTS), now=T0)

    # the feed went dark on BTC between the tick and the reconcile
    partial = LivePositionMonitor(
        broker=broker,
        marks_source=lambda: {AAPL: 100.0},
        fx_source=FX,
        book="e2e-darkfeed",
    )
    partial.observe(result)

    pnl = partial.snapshot(now=T0)
    dark = next(s for s in pnl.by_symbol if s.symbol == str(BTC))
    assert dark.mark is None
    assert dark.unrealized_pnl is None
    assert dark.market_value is None  # NOT 0.2 * 50_000 held at cost
    assert dark.unmarkable_reason == "missing_mark"
    assert pnl.complete is False

    report = partial.reconcile(now=T0)
    assert BreakKind.UNMARKABLE in {b.kind for b in report.breaks}
    assert report.status is ReconcileStatus.BREAK


def test_e2e_realized_pnl_appears_after_a_round_trip(tmp_path: Path) -> None:
    sink = RecordingSink()
    heartbeat, _broker, _trade_db, monitor, _root = _stack(tmp_path, sink=sink)
    monitor.observe(heartbeat.run_once(dict(MARKS), {AAPL: 0.20}, now=T0))

    # price up 10%, then flatten AAPL entirely
    up = {AAPL: 110.0, BTC: 50_000.0}
    monitor.marks_source = lambda: dict(up)
    monitor.observe(heartbeat.run_once(dict(up), {AAPL: 0.0}, now=T0))

    pnl = monitor.snapshot(now=T0)
    aapl = next(s for s in pnl.by_symbol if s.symbol == str(AAPL))
    assert aapl.qty == pytest.approx(0.0)
    # 200 shares bought @100, sold @110, less the market's measured cost
    assert aapl.gross_realized_pnl == pytest.approx(2_000.0)
    assert aapl.fees > 0.0  # cost_profile is NOT relaxed for a small book
    assert aapl.realized_pnl == pytest.approx(2_000.0 - aapl.fees)
    assert aapl.unrealized_pnl == pytest.approx(0.0)
    assert monitor.reconcile(now=T0).status is ReconcileStatus.CLEAN


def test_e2e_a_long_to_short_reversal_still_reconciles_clean(tmp_path: Path) -> None:
    """The case this suite used to route around (qs-7hjy): flipping THROUGH flat.

    Every other test here either adds, reduces, or flattens — the one path that was
    never driven end-to-end is the sign flip, and it was the one that was broken.
    ``PaperBroker._upsert_position`` branched on the *sign* of the fill, so a
    reversal kept the closed long leg's average and handed the new short a price the
    venue never quoted; the keeper (correctly) reopens at the fill, so reconcile was
    guaranteed to raise ``BreakKind.PRICE`` on any flip. That made "a reversal still
    reconciles inside tolerance" an untested claim — this test is the evidence.
    """
    sink = RecordingSink()
    heartbeat, broker, _trade_db, monitor, _root = _stack(tmp_path, sink=sink)
    monitor.observe(heartbeat.run_once(dict(MARKS), {AAPL: 0.20}, now=T0))
    assert broker.positions()[0].qty == pytest.approx(200.0)

    # price moves, THEN the book flips its sign: the new short's cost basis must be
    # the flip's fill, not the long's 100.0.
    up = {AAPL: 110.0, BTC: 50_000.0}
    monitor.marks_source = lambda: dict(up)
    monitor.observe(heartbeat.run_once(dict(up), {AAPL: -0.20}, now=T0))

    venue = next(p for p in broker.positions() if str(p.symbol) == str(AAPL))
    ours = next(s for s in monitor.keeper.states() if str(s.symbol) == str(AAPL))
    assert venue.qty < 0.0, "this test is worthless unless the book actually flipped"
    assert ours.qty == pytest.approx(venue.qty)
    # the flip filled at the new mark (slippage_bps=0), NOT at the old 100.0 entry
    assert venue.avg_price == pytest.approx(110.0)
    assert ours.avg_cost == pytest.approx(venue.avg_price)

    report = monitor.reconcile(now=T0)
    assert report.status is ReconcileStatus.CLEAN, report.summary()
    assert BreakKind.PRICE not in {b.kind for b in report.breaks}
    assert sink.events == []
