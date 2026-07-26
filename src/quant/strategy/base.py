"""Strategy ABC. Strategies emit discrete entries/exits (as a signed Series)
that engines translate into orders. This keeps strategy logic engine-agnostic."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Signal:
    """Signal series convention:  1 = long entry, -1 = short entry, 0 = flat."""

    long_entries: pd.Series
    long_exits: pd.Series
    short_entries: pd.Series | None = None
    short_exits: pd.Series | None = None


class Strategy(ABC):
    name: str = "strategy"

    @abstractmethod
    def signals(self, bars: pd.DataFrame) -> Signal:
        """Produce entry/exit booleans aligned with bars (batch path).

        This is the research / backtest / gate path — it must be **causal**
        (truncation-invariant), which ``run_experiment`` enforces.
        """

    def on_bar(self, bar: pd.Series) -> Signal | None:
        """Optional event-driven hook (qs-lve.9): react to ONE new bar, returning a
        1-row :class:`Signal` indexed by that bar's timestamp (``bar.name``).

        The live / event-driven path (Nautilus ``signal_source='incremental'`` today;
        ``TradingNode`` in ``qs-lve.17``) calls this once per bar in order, so a
        *stateful* strategy can react without recomputing ``signals`` over the full
        history. Default ``None`` = batch-only (the engine falls back to ``signals``).

        A strategy that implements both MUST keep them consistent: ``on_bar(bar_k)``
        must decide the same as ``signals(history)`` at bar ``k`` — that equivalence
        is exactly the backtest-live parity proven in ``qs-lve.7``.
        """
        return None

    def supports_events(self) -> bool:
        """True iff this strategy overrides :meth:`on_bar` (has a native event path)."""
        return type(self).on_bar is not Strategy.on_bar
