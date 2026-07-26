"""qs-lve.9 — Strategy ABC opt-in event callback (on_bar) for the live/event-driven
path, alongside the batch signals() research path. The two must stay consistent for
a causal strategy (that consistency IS backtest-live parity). Hermetic."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class _BatchOnly(Strategy):
    name = "batch-only"

    def signals(self, bars: pd.DataFrame) -> Signal:
        e = bars["close"] > 100
        return Signal(long_entries=e.fillna(False), long_exits=pd.Series(False, index=bars.index))


class _EventThreshold(Strategy):
    """Same cross logic implemented BOTH ways: batch signals (uses shift(1)) and a
    STATEFUL on_bar (remembers the previous close). Enter on up-cross of enter_at,
    exit on up-cross of exit_at — causal, so the two paths agree bar-for-bar."""

    name = "event-threshold"

    def __init__(self, enter_at: float, exit_at: float) -> None:
        self.enter_at = enter_at
        self.exit_at = exit_at
        self._prev: float | None = None

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"]
        prev = close.shift(1)
        le = (prev <= self.enter_at) & (close > self.enter_at)
        lx = (prev <= self.exit_at) & (close > self.exit_at)
        return Signal(long_entries=le.fillna(False), long_exits=lx.fillna(False))

    def on_bar(self, bar: pd.Series) -> Signal | None:
        c = float(bar["close"])
        p = self._prev
        self._prev = c
        le = p is not None and p <= self.enter_at < c
        lx = p is not None and p <= self.exit_at < c
        idx = pd.Index([bar.name])
        return Signal(
            long_entries=pd.Series([le], index=idx),
            long_exits=pd.Series([lx], index=idx),
        )


def _bars(n: int = 20, lo: float = 90.0, hi: float = 130.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="1min", tz="UTC")
    px = np.linspace(lo, hi, n)
    return pd.DataFrame({"open": px, "high": px, "low": px, "close": px, "volume": 1.0}, index=idx)


def test_supports_events_detects_override() -> None:
    assert not _BatchOnly().supports_events()
    assert _EventThreshold(100.0, 120.0).supports_events()


def test_default_on_bar_is_none() -> None:
    bars = _bars()
    assert _BatchOnly().on_bar(bars.iloc[0]) is None


def test_on_bar_matches_signals_bar_for_bar() -> None:
    """The event path (stateful on_bar, one bar at a time) yields the same per-bar
    decision as the batch signals() last-row at each k — parity by construction."""
    bars = _bars()
    strat = _EventThreshold(100.0, 120.0)
    full = strat.signals(bars)  # batch path (independent instance state ok: signals is pure)
    ev = _EventThreshold(100.0, 120.0)
    for k in range(len(bars)):
        s = ev.on_bar(bars.iloc[k])
        assert s is not None
        assert bool(s.long_entries.iloc[-1]) == bool(full.long_entries.iloc[k])
        assert bool(s.long_exits.iloc[-1]) == bool(full.long_exits.iloc[k])
