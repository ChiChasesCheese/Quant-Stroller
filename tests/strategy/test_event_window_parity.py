"""Batch↔event parity verification for lookback strategies (qs-lve.13 AC④).

`test_event_callbacks` pins parity for a memoryless threshold strategy, where the two paths
agree trivially. The bug class that actually bites the event-driven rewrite lives in
strategies with memory: a live path answering from a truncated window diverges from the gated
research path SILENTLY — nothing errors, the backtest just stops describing the book that is
trading.

Seam under test: :func:`quant.strategy.event_window.verify_parity`. It does not promise
parity; it PROVES or DISPROVES it for a specific (strategy, window) pair on real bars, so the
divergence surfaces before deployment instead of inside a live book.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy
from quant.strategy.event_window import EventWindowStrategy, verify_parity


def _bars(n: int = 300, seed: int = 11) -> pd.DataFrame:
    """Bars that actually TRIGGER a Bollinger strategy. A fixture on which nothing fires would
    compare False to False on every bar and pass by construction — the tautological test the
    discipline warns about; ``ParityReport.informative`` exists to make that visible."""
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0018, 0.010, n)
    r[::17] = -0.055  # periodic sharp dips pierce the lower band
    close = 100 * np.cumprod(1 + r)
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.004,
            "low": close * 0.996,
            "close": close,
            "volume": np.full(n, 1e6),
        },
        index=idx,
    )


class _WindowPure(Strategy):
    """A strategy whose answer depends only on the last ``lookback`` bars — no carried state,
    so a rolling window CAN reproduce it exactly."""

    name = "window_pure"

    def __init__(self, lookback: int = 10) -> None:
        self.lookback = lookback
        self.params = {"lookback": lookback}

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float)
        mom = close.pct_change(self.lookback, fill_method=None)
        return Signal(
            long_entries=(mom > 0.02).fillna(False), long_exits=(mom < -0.02).fillna(False)
        )


def test_window_pure_strategy_proves_parity() -> None:
    bars = _bars()
    report = verify_parity(_WindowPure(lookback=10), bars, window=30)
    assert report.agreed, report.detail
    assert report.informative, "fixture fired nothing — the agreement would be vacuous"
    assert report.n_compared > 200


class _MaxHoldStrategy(Strategy):
    """Enters on a fixed schedule and holds every position for exactly ``max_hold`` bars
    before a forced exit, regardless of price — the same *shape* of path-dependent memory as
    BBReversion's time-stop (a carried position + a hold-counter that a fixed-size window
    cannot see past), without needing the whole indicator stack. Price-independent by design
    so the fixture's entry count is deterministic rather than depending on the random walk."""

    name = "max_hold_stub"

    def __init__(self, entry_every: int = 30, max_hold: int = 52) -> None:
        self.entry_every = int(entry_every)
        self.max_hold = int(max_hold)
        self.params = {"entry_every": self.entry_every, "max_hold": self.max_hold}

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        entries = np.zeros(n, dtype=bool)
        exits = np.zeros(n, dtype=bool)
        held = 0
        in_pos = False
        for t in range(n):
            if not in_pos and t > 0 and t % self.entry_every == 0:
                in_pos = True
                held = 1
                entries[t] = True
            elif in_pos:
                held += 1
                if held > self.max_hold:
                    in_pos = False
                    exits[t] = True
        index = bars.index
        return Signal(
            long_entries=pd.Series(entries, index=index),
            long_exits=pd.Series(exits, index=index),
        )


def test_path_dependent_strategy_is_caught_not_silently_wrong() -> None:
    """A strategy that carries a position forward and counts held bars for a max-hold stop has
    memory exceeding any fixed window shorter than that hold. The verifier must SAY so — that
    is the whole value: a loud pre-deployment failure instead of a book that quietly drifts
    from its backtest."""
    bars = _bars()
    inner = _MaxHoldStrategy(entry_every=30, max_hold=52)
    assert int(inner.signals(bars).long_entries.sum()) >= 5  # fixture has teeth

    report = verify_parity(inner, bars, window=50)
    assert not report.agreed
    assert report.first_divergence is not None
    assert "window=50" in report.detail and "on_bar" in report.detail


def test_warmup_emits_nothing_rather_than_a_wrong_answer() -> None:
    bars = _bars(n=60)
    live = EventWindowStrategy(_WindowPure(), window=50)
    assert all(live.on_bar(bars.iloc[k]) is None for k in range(10))


def test_window_is_bounded_so_a_long_lived_process_does_not_grow_without_end() -> None:
    bars = _bars(n=500)
    live = EventWindowStrategy(_WindowPure(), window=50)
    for k in range(len(bars)):
        live.on_bar(bars.iloc[k])
    assert len(live.buffer) <= 50


def test_supports_events_is_true_for_the_wrapper() -> None:
    assert EventWindowStrategy(_WindowPure(), window=50).supports_events()
