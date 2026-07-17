"""Coverage gaps in quant.execution.protections (mirror tests/strategy/test_protections)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.execution.protections import (
    ClosedTrade,
    MaxDrawdownStop,
    ProtectionContext,
    StoplossGuard,
)


def _t(day: int) -> datetime:
    return datetime(2020, 1, day, tzinfo=UTC)


def test_stoploss_guard_per_pair_locks_only_hot_symbols() -> None:
    # per_pair=True: halt each symbol that hit max_losses, not a global lock.
    trades = [
        ClosedTrade("us.stock.AAPL", -0.02, _t(2)),
        ClosedTrade("us.stock.AAPL", -0.01, _t(3)),
        ClosedTrade("us.stock.MSFT", -0.01, _t(3)),  # only one loss -> no lock
    ]
    ctx = ProtectionContext(now=_t(4), closed_trades=trades)
    guard = StoplossGuard(
        window=timedelta(days=5), max_losses=2, lock=timedelta(days=2), per_pair=True
    )
    locks = guard.evaluate(ctx)
    assert len(locks) == 1
    assert locks[0].symbol == "us.stock.AAPL"
    assert locks[0].covers("us.stock.AAPL", _t(4))
    assert not locks[0].covers("us.stock.MSFT", _t(4))


def test_max_drawdown_stop_noop_without_usable_equity() -> None:
    prot = MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=10), lock=timedelta(days=1))
    assert prot.evaluate(ProtectionContext(now=_t(3), equity=None)) == []
    assert prot.evaluate(ProtectionContext(now=_t(3), equity=pd.Series(dtype=float))) == []

    # equity exists but entirely before the lookback window -> empty slice
    old = pd.Series([100.0, 110.0], index=[_t(1), _t(2)])
    assert prot.evaluate(ProtectionContext(now=_t(20), equity=old)) == []

    # non-positive peak must not divide / emit a lock
    zero_peak = pd.Series([0.0, 0.0], index=[_t(1), _t(2)])
    assert prot.evaluate(ProtectionContext(now=_t(2), equity=zero_peak)) == []
