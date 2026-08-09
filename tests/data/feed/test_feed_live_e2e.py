"""e2e (qs-lve.10): ReplayFeed → FeedMarks → LiveHeartbeat → PaperBroker fill.

Hermetic, no network, no creds. This is the loop `.13`/`.17` will drive: the feed
supplies the live marks that the live engine used to receive from an external caller.
The paper broker path itself is unchanged — no second OMS, no second mark source.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.data.feed.events import FeedGap, GapReason, TradeTick
from quant.data.feed.marks import FeedMarks, pump_marks
from quant.data.feed.replay import ReplayFeed
from quant.data.feed.sequencer import SequencePolicy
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


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


def _trade(sec: int, price: float) -> TradeTick:
    at = _ts(f"2024-01-02 14:30:{sec:02d}")
    return TradeTick(symbol=AAPL, ts=at, price=price, size=1.0, side="B", recv_ts=at)


def _heartbeat(tmp_path: Path) -> tuple[LiveHeartbeat, PaperBroker, TradeDB]:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, min_trade_notional=0.0, clearance=_CLEARANCE)
    db = TradeDB(tmp_path / "trades.db")
    return LiveHeartbeat(engine, db), broker, db


async def test_replay_feed_marks_drive_a_paper_order(tmp_path: Path) -> None:
    feed = ReplayFeed([_trade(0, 100.0), _trade(1, 100.0)])
    marks = FeedMarks(max_age_sec=5.0, clock=lambda: _ts("2024-01-02 14:30:02"))
    events = await pump_marks(feed, marks)
    assert [type(e).__name__ for e in events] == ["TradeTick", "TradeTick"]

    hb, broker, db = _heartbeat(tmp_path)
    result = hb.run_once(marks.marks(), {AAPL: 0.10}, fee_bps=0.0)

    assert len(result.submitted) == 1
    assert result.submitted[0].side == OrderSide.BUY
    assert result.submitted[0].qty == 100.0
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 100.0
    fills = db.fills()
    assert len(fills) == 1
    assert fills[0].price == 100.0


async def test_stale_feed_marks_make_the_tick_a_no_op_rather_than_trading_on_a_ghost(
    tmp_path: Path,
) -> None:
    """The whole point: a dead feed must not become a confident order."""
    feed = ReplayFeed([_trade(0, 100.0)])
    marks = FeedMarks(max_age_sec=5.0, clock=lambda: _ts("2024-01-02 14:35:00"))
    await pump_marks(feed, marks)
    assert marks.marks() == {}

    hb, broker, db = _heartbeat(tmp_path)
    result = hb.run_once(marks.marks(), {AAPL: 0.10}, fee_bps=0.0)

    assert result.submitted == []
    assert str(AAPL) in result.skipped
    assert broker.positions() == []
    assert db.orders() == []


async def test_gap_across_a_reconnect_blocks_the_mark_until_a_fresh_print(
    tmp_path: Path,
) -> None:
    feed = ReplayFeed(
        [_trade(0, 100.0), _trade(6, 110.0)],
        disconnect_after=[1],
        policy=SequencePolicy(stale_after_sec=None),
    )
    marks = FeedMarks(max_age_sec=600.0, clock=lambda: _ts("2024-01-02 14:31:00"))
    events = []
    hb, _broker, db = _heartbeat(tmp_path)

    async for event in feed.stream():
        marks.apply(event)
        events.append(event)
        if isinstance(event, FeedGap) and event.reason is GapReason.RECONNECT:
            # right after the reconnect marker, the pre-disconnect price is refused
            assert marks.marks() == {}
            assert hb.run_once(marks.marks(), {AAPL: 0.10}, fee_bps=0.0).submitted == []

    reasons = [e.reason for e in events if isinstance(e, FeedGap)]
    assert reasons == [GapReason.DISCONNECT, GapReason.RECONNECT]
    # the post-reconnect print re-enables trading, at the NEW price (never the old one)
    assert marks.marks() == {AAPL: 110.0}
    result = hb.run_once(marks.marks(), {AAPL: 0.10}, fee_bps=0.0)
    assert len(result.submitted) == 1
    assert db.fills()[0].price == 110.0


async def test_marks_fn_plugs_into_the_live_heartbeat_loop(tmp_path: Path) -> None:
    feed = ReplayFeed([_trade(0, 100.0)])
    marks = FeedMarks(max_age_sec=5.0, clock=lambda: _ts("2024-01-02 14:30:02"))
    await pump_marks(feed, marks)

    hb, broker, db = _heartbeat(tmp_path)
    ticks = hb.run(
        marks_fn=marks.marks_fn(),
        weights_fn=lambda: {AAPL: 0.10},
        interval_sec=0.0,
        max_ticks=3,
        fee_bps=0.0,
    )
    assert ticks == 3
    assert len(db.fills()) == 1  # only the first tick has a delta to trade
    assert {str(p.symbol): p.qty for p in broker.positions()}[str(AAPL)] == 100.0
