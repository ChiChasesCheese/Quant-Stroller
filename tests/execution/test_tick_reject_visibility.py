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
from quant.core.types import OrderStatus
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _engine(cash: float, slippage_bps: float) -> tuple[LiveEngine, BrokerRouter]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=slippage_bps)
    router = BrokerRouter([broker])
    engine = LiveEngine(
        router,
        RiskManager(max_position_pct=1.0, max_gross_exposure=1.5),
        min_trade_notional=0.0,
        clearance=_CLEARANCE,
    )
    return engine, router


def test_a_venue_reject_is_reported_not_silently_absent() -> None:
    """Every submitted order must end up somewhere.

    The scenario that first exposed this -- a fully-invested book whose last leg overdrew by
    exactly the slippage -- is now prevented upstream by affordability trimming, so it can no
    longer produce a reject. The invariant it revealed outlives it: venues refuse orders for
    reasons we cannot pre-empt (halts, tick size, margin), and a refusal that lands in none of
    fills/blocked/skipped is a book quietly failing to trade. A broker that always refuses
    keeps that pinned."""

    class _RefusingBroker(PaperBroker):
        def submit(self, order):  # type: ignore[no-untyped-def]
            order.status = OrderStatus.REJECTED
            return order

    a = Symbol.parse("us.stock.AAA")
    broker = _RefusingBroker(initial_cash=1_000_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    engine = LiveEngine(
        router,
        RiskManager(max_position_pct=1.0, max_gross_exposure=1.5),
        min_trade_notional=0.0,
        clearance=_CLEARANCE,
    )

    tick = engine.tick({a: 100.0}, {a: 1.0}, now=pd.Timestamp("2024-01-02", tz="UTC"), fee_bps=0.0)

    assert tick.rejected, "a venue refusal must be reported, not absent"
    n_accounted = len(tick.fills) + len(tick.blocked) + len(tick.skipped) + len(tick.rejected)
    assert n_accounted == len(tick.submitted), (
        f"every submitted order must end up somewhere: submitted={len(tick.submitted)} "
        f"filled={len(tick.fills)} blocked={len(tick.blocked)} skipped={len(tick.skipped)} "
        f"rejected={len(tick.rejected)}"
    )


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


def test_a_buy_is_trimmed_to_what_the_account_can_actually_pay_for() -> None:
    """The root cause behind the rejects, not just their visibility.

    Sizing against *equity* is right for a target weight, but the order has to be paid for in
    *cash*, and the fill lands at ``mark x (1 + slippage)``. A fully-invested book therefore
    asks for exactly one slippage more than it holds on its last leg. Rejecting the whole leg
    leaves the book far from target (30% in cash here); trimming it leaves the book within a
    rounding error of target. Trimming is strictly closer to what was asked for."""
    a, b = Symbol.parse("us.stock.AAA"), Symbol.parse("us.stock.BBB")
    engine, router = _engine(1_000_000.0, slippage_bps=10.0)

    tick = engine.tick(
        {a: 100.0, b: 50.0},
        {a: 0.7, b: 0.3},
        now=pd.Timestamp("2024-01-02", tz="UTC"),
        fee_bps=0.0,
    )

    assert not tick.rejected, "an unpayable order should be trimmed, not submitted and refused"
    assert len(tick.fills) == 2, "both legs must establish"
    # Cash left over must be a rounding remainder, not a whole missing leg.
    assert router.account().cash < 1_000_000.0 * 0.01, (
        f"book should be ~fully invested; {router.account().cash:,.0f} left in cash means a "
        f"leg silently failed to establish"
    )


def test_a_buy_with_no_affordable_lot_is_reported_rather_than_submitted_to_be_refused() -> None:
    """When even one lot is unaffordable there is nothing to trim to. That must surface as a
    named outcome -- sending a doomed order to the venue just relocates the silence."""
    a = Symbol.parse("us.stock.AAA")
    engine, _r = _engine(50.0, slippage_bps=10.0)  # 50 dollars, price 100 -> not one share

    tick = engine.tick({a: 100.0}, {a: 1.0}, now=pd.Timestamp("2024-01-02", tz="UTC"), fee_bps=0.0)
    assert not tick.fills
    assert tick.skipped or tick.rejected, "an unaffordable target must be reported somewhere"
