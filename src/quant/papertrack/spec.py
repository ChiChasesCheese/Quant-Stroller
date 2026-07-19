"""BookSpec + Schedule — the declarative half of the paper-track framework.

A *book* on the paper track is fully described by data: its universe, a causal
``target_weights`` callback, WHEN that callback is re-evaluated (``Schedule``),
at which **mark points** of each bar the execution loop ticks (``mark_fields``
— the key that makes a close→open overnight holding a first-class citizen), and
the execution/risk/cost knobs. ``run_track`` (track.py) is the imperative half
that replays any spec through the full ``LiveEngine`` path.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import pandas as pd

# Causal weight callback: (field-panels, asof, mark field) -> new target weights.
# Return a dict to rebalance ({} = flatten to cash), or None to keep the current
# targets (e.g. during signal warm-up). Only data at index <= asof may be read.
WeightFn = Callable[[Mapping[str, pd.DataFrame], pd.Timestamp, str], dict[str, float] | None]


@dataclass(frozen=True)
class Schedule:
    """When ``target_weights`` is re-evaluated, as a pure function of the clock.

    ``fires(prev_bar, bar, field)`` is stateless and deterministic: ``freq``
    picks the calendar boundary ("D" every bar, "W" ISO-week change, "M" month
    change) and ``fields`` names the mark points of the bar at which the
    re-evaluation happens (an overnight book fires at BOTH "open" and "close").
    """

    freq: str = "M"
    fields: tuple[str, ...] = ("close",)

    @classmethod
    def monthly(cls, fields: tuple[str, ...] = ("close",)) -> Schedule:
        return cls(freq="M", fields=fields)

    @classmethod
    def weekly(cls, fields: tuple[str, ...] = ("close",)) -> Schedule:
        return cls(freq="W", fields=fields)

    @classmethod
    def daily(cls, fields: tuple[str, ...] = ("close",)) -> Schedule:
        return cls(freq="D", fields=fields)

    def fires(self, prev_bar: pd.Timestamp | None, bar: pd.Timestamp, field: str) -> bool:
        if field not in self.fields:
            return False
        if prev_bar is None:
            return True  # first bar of the track
        if self.freq == "D":
            return True
        if self.freq == "W":
            return bool(bar.isocalendar()[:2] != prev_bar.isocalendar()[:2])
        if self.freq == "M":
            return (bar.year, bar.month) != (prev_bar.year, prev_bar.month)
        raise ValueError(f"unknown schedule freq {self.freq!r}")


@dataclass(frozen=True)
class BookSpec:
    """Everything that defines one book on the paper track — as data.

    ``mark_fields`` is the ordered sequence of price fields the execution loop
    ticks at within each bar (session order). The default ``("close",)`` is the
    classic one-mark-a-day book; ``("open", "close")`` gives an overnight book
    two first-class mark points, so "buy at close, sell at next open" is just a
    schedule + weight callback, not a hack.

    ``target_weights`` is re-evaluated whenever ``schedule.fires``; it must be
    causal (only panel data at index <= asof). Returning ``None`` keeps the
    current targets (signal warm-up); ``{}`` flattens the book to cash.

    ``expected_fee_bps`` is the one-way cost charged to the *vectorized expected
    stream* the live replay is reconciled against; ``None`` resolves it from the
    market's measured :func:`~quant.core.cost_model.cost_bps` at
    ``cost_scenario`` — never a hard-coded number.
    """

    name: str
    market: str  # config/markets key, e.g. "us.stock" / "cn.stock"
    universe: tuple[str, ...]
    target_weights: WeightFn
    schedule: Schedule
    mark_fields: tuple[str, ...] = ("close",)
    initial_cash: float = 1_000_000.0
    max_position_pct: float = 0.25  # RiskManager: single-trade notional cap
    max_gross_exposure: float = 0.95  # RiskManager: gross ceiling on BUYs
    slippage_bps: float = 2.0  # PaperBroker fill slippage
    min_trade_notional: float = 500.0  # LiveEngine rebalance band
    cost_scenario: str = "central"  # cost_model scenario for the expected stream
    expected_fee_bps: float | None = None  # explicit override (tests / promoted configs)
