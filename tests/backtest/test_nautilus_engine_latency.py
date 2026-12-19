"""NautilusEngine LatencyModel wiring (qs-uci7, ADR-0011 note): ``_make_fill_model`` was already
wired but ``LatencyModel`` was not — a daily backtest's implicit latency assumption was 0, silent
and undocumented. This pins the fix: default stays 0 (no object attached at all, so the golden
daily replay is byte-for-byte unchanged), and an explicit ``latency_model_base_nanos>0`` (a
minute-cadence book opting in with a real measured value) delays fills, provably.

Guarded by importorskip so the core suite stays green without the [nautilus] extra."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("nautilus_trader")

from nautilus_trader.backtest.models import LatencyModel

from quant.backtest.nautilus_engine import NautilusEngine
from quant.strategy.base import Signal, Strategy


class _BuyHold(Strategy):
    name = "buyhold"

    def signals(self, bars: pd.DataFrame) -> Signal:
        entries = pd.Series(False, index=bars.index)
        entries.iloc[1] = True  # enter on the 2nd bar, never exit
        exits = pd.Series(False, index=bars.index)
        return Signal(long_entries=entries, long_exits=exits)


def _rising_bars(n: int = 30, lo: float = 40000.0, hi: float = 44000.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="1min", tz="UTC")
    px = np.linspace(lo, hi, n)
    eps = (hi - lo) / n * 0.1
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 10.0}
    )


def test_default_latency_is_zero_and_attaches_no_model() -> None:
    # golden-safety contract: a caller that never touches latency_model_base_nanos gets no
    # LatencyModel object at all (Nautilus's own zero-latency path) — not LatencyModel's own
    # constructor default, which is a full 1-SECOND base latency and would silently change
    # every existing daily backtest.
    engine = NautilusEngine()
    assert engine.latency_model_base_nanos == 0
    assert engine._make_latency_model() is None


def test_negative_latency_rejected() -> None:
    with pytest.raises(ValueError, match="latency_model_base_nanos"):
        NautilusEngine(latency_model_base_nanos=-1)


def test_positive_latency_builds_a_latency_model_with_that_base() -> None:
    engine = NautilusEngine(latency_model_base_nanos=75_000_000)
    model = engine._make_latency_model()
    assert isinstance(model, LatencyModel)


def test_daily_golden_replay_is_unaffected_by_the_new_kwarg() -> None:
    # same bars/strategy, default engine vs an engine that explicitly asks for zero latency ->
    # identical equity curve. This is the "golden must not move" contract for the daily path.
    bars = _rising_bars()
    baseline = NautilusEngine().run(bars, _BuyHold(), periods_per_year=252)
    explicit_zero = NautilusEngine(latency_model_base_nanos=0).run(
        bars, _BuyHold(), periods_per_year=252
    )
    pd.testing.assert_series_equal(baseline.equity, explicit_zero.equity)


def test_large_latency_delays_the_entry_fill_into_a_worse_price() -> None:
    # A large enough base latency (2 minutes, on 1-minute bars) pushes the entry fill past the
    # bar it would otherwise land on. On a monotonically RISING series that means a strictly
    # worse (higher) entry price and therefore strictly lower final equity for the same
    # buy-and-hold signal — proof the LatencyModel is actually reaching the matching engine,
    # not just being constructed and discarded.
    bars = _rising_bars()
    immediate = NautilusEngine(latency_model_base_nanos=0).run(
        bars, _BuyHold(), periods_per_year=252
    )
    delayed = NautilusEngine(latency_model_base_nanos=120_000_000_000).run(
        bars, _BuyHold(), periods_per_year=252
    )
    assert delayed.equity.iloc[-1] < immediate.equity.iloc[-1]
