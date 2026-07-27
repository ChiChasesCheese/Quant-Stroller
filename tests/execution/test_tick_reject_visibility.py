"""A venue reject must appear in the tick result (found by the first dry-run, qs-8zjb).

``TickResult`` has ``blocked`` (the risk manager refused) and ``skipped`` (below the rebalance
band). It had nowhere for **the venue refused** -- so a ``PaperBroker`` reject for insufficient
cash vanished: not filled, not blocked, not skipped, just absent.

Measured on the first end-to-end dry run: a fully-invested two-asset book with 10bps slippage
submitted 490 orders and filled 240. The other 250 were rejected for insufficient cash --
because the engine sizes against equity while the fill happens at ``mark x (1 + slippage)``,
so the last order of a fully-invested book always overdraws by exactly the slippage. The book
therefore sat ~30% in cash for the whole track and **nothing in the result said so**. In a
falling market it even looked like outperformance.

Numbers are not what this fixes -- visibility is. A book that silently fails to establish half
its positions must not produce a tick result that reads as normal.
"""

from __future__ import annotations

import pandas as pd

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter


def _engine(cash: float, slippage_bps: float) -> tuple[LiveEngine, BrokerRouter]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=slippage_bps)
    router = BrokerRouter([broker])
    engine = LiveEngine(
        router,
        RiskManager(max_position_pct=1.0, max_gross_exposure=1.5),
        dry_run=True,
        min_trade_notional=0.0,
    )
    return engine, router


def test_a_venue_reject_is_reported_not_silently_absent() -> None:
    """The core of the finding. Two orders that together spend the whole account: with
    slippage the second cannot be paid for, and its rejection must be visible."""
    a, b = Symbol.parse("us.stock.AAA"), Symbol.parse("us.stock.BBB")
    engine, _router = _engine(1_000_000.0, slippage_bps=10.0)

    tick = engine.tick(
        {a: 100.0, b: 50.0},
        {a: 0.7, b: 0.3},
        now=pd.Timestamp("2024-01-02", tz="UTC"),
        fee_bps=0.0,
    )

    assert hasattr(tick, "rejected"), (
        "TickResult has blocked (risk refused) and skipped (below band) but nowhere for "
        "'the venue refused' — so a reject vanishes from the result entirely"
    )
    n_accounted = len(tick.fills) + len(tick.blocked) + len(tick.skipped) + len(tick.rejected)
    assert n_accounted == len(tick.submitted), (
        f"every submitted order must end up somewhere: submitted={len(tick.submitted)} "
        f"filled={len(tick.fills)} blocked={len(tick.blocked)} skipped={len(tick.skipped)} "
        f"rejected={len(tick.rejected)}"
    )
    assert tick.rejected, "the second order cannot be paid for at mark x (1 + slippage)"


def test_with_no_slippage_the_same_book_fills_everything() -> None:
    """The control. Without slippage the sizing is exact, nothing is rejected -- which is why
    the defect stayed invisible in every frictionless test."""
    a, b = Symbol.parse("us.stock.AAA"), Symbol.parse("us.stock.BBB")
    engine, _ = _engine(1_000_000.0, slippage_bps=0.0)

    tick = engine.tick(
        {a: 100.0, b: 50.0},
        {a: 0.7, b: 0.3},
        now=pd.Timestamp("2024-01-02", tz="UTC"),
        fee_bps=0.0,
    )
    assert not tick.rejected
    assert len(tick.fills) == len(tick.submitted)
