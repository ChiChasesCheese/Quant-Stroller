from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.execution.protections import (
    ClosedTrade,
    CooldownPeriod,
    MaxDrawdownStop,
    PairLock,
    ProtectionContext,
    ProtectionManager,
    StoplossGuard,
)


def _t(day: int) -> datetime:
    return datetime(2020, 1, day, tzinfo=UTC)


# ---- PairLock --------------------------------------------------------------


def test_pairlock_covers_symbol_and_respects_expiry() -> None:
    lock = PairLock(symbol="us.stock.AAPL", until=_t(5), reason="x")
    assert lock.covers("us.stock.AAPL", _t(4))
    assert not lock.covers("us.stock.AAPL", _t(5))  # until is exclusive
    assert not lock.covers("us.stock.MSFT", _t(4))  # different symbol


def test_global_pairlock_covers_any_symbol() -> None:
    lock = PairLock(symbol=None, until=_t(5), reason="halt")
    assert lock.covers("us.stock.AAPL", _t(4))
    assert lock.covers("anything", _t(4))


# ---- CooldownPeriod --------------------------------------------------------


def test_cooldown_locks_symbol_after_close_then_expires() -> None:
    ctx = ProtectionContext(
        now=_t(2),
        closed_trades=[ClosedTrade(symbol="us.stock.AAPL", pnl=0.01, close_time=_t(1))],
    )
    locks = CooldownPeriod(duration=timedelta(days=3)).evaluate(ctx)
    assert len(locks) == 1
    assert locks[0].symbol == "us.stock.AAPL"
    assert locks[0].covers("us.stock.AAPL", _t(2))  # within cooldown
    assert not locks[0].covers("us.stock.AAPL", _t(4))  # close(1)+3d = 4, expired


# ---- StoplossGuard ---------------------------------------------------------


def test_stoploss_guard_global_lock_when_losses_exceed_threshold() -> None:
    trades = [
        ClosedTrade("us.stock.AAPL", -0.02, _t(2)),
        ClosedTrade("us.stock.MSFT", -0.01, _t(3)),
        ClosedTrade("us.stock.JPM", 0.05, _t(3)),  # a win, ignored
    ]
    ctx = ProtectionContext(now=_t(4), closed_trades=trades)
    guard = StoplossGuard(window=timedelta(days=5), max_losses=2, lock=timedelta(days=2))
    locks = guard.evaluate(ctx)
    assert len(locks) == 1
    assert locks[0].symbol is None  # global
    assert locks[0].covers("anything", _t(4))


def test_stoploss_guard_no_lock_below_threshold_or_outside_window() -> None:
    guard = StoplossGuard(window=timedelta(days=3), max_losses=2, lock=timedelta(days=2))
    # only one loss in window -> no lock
    ctx1 = ProtectionContext(now=_t(4), closed_trades=[ClosedTrade("A", -0.02, _t(3))])
    assert guard.evaluate(ctx1) == []
    # two losses but both older than the window -> no lock
    ctx2 = ProtectionContext(
        now=_t(10),
        closed_trades=[ClosedTrade("A", -0.02, _t(1)), ClosedTrade("B", -0.02, _t(2))],
    )
    assert guard.evaluate(ctx2) == []


# ---- MaxDrawdownStop -------------------------------------------------------


def test_max_drawdown_stop_locks_when_breached() -> None:
    eq = pd.Series([100.0, 110.0, 99.0], index=[_t(1), _t(2), _t(3)])  # dd from 110 to 99 = 10%
    ctx = ProtectionContext(now=_t(3), equity=eq)
    prot = MaxDrawdownStop(max_drawdown=0.08, lookback=timedelta(days=10), lock=timedelta(days=2))
    locks = prot.evaluate(ctx)
    assert len(locks) == 1 and locks[0].symbol is None

    shallow = MaxDrawdownStop(
        max_drawdown=0.20, lookback=timedelta(days=10), lock=timedelta(days=2)
    )
    assert shallow.evaluate(ctx) == []  # 10% < 20% threshold


# ---- ProtectionManager -----------------------------------------------------


def test_manager_merges_locks_and_reports_active() -> None:
    mgr = ProtectionManager([CooldownPeriod(duration=timedelta(days=3))])
    ctx = ProtectionContext(now=_t(2), closed_trades=[ClosedTrade("us.stock.AAPL", 0.0, _t(1))])
    mgr.update(ctx)
    assert mgr.is_locked("us.stock.AAPL", _t(2))
    assert not mgr.is_locked("us.stock.MSFT", _t(2))
    # after expiry the lock is no longer active
    assert not mgr.is_locked("us.stock.AAPL", _t(4))
    assert mgr.locked_symbols(["us.stock.AAPL", "us.stock.MSFT"], _t(2)) == {"us.stock.AAPL"}


def test_manager_drops_expired_locks_on_update() -> None:
    mgr = ProtectionManager([])
    mgr._locks = [PairLock("A", _t(2), "old")]
    mgr.update(ProtectionContext(now=_t(3)))  # now past expiry
    assert mgr.active_locks(_t(3)) == []
