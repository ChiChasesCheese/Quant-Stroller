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
        """Produce entry/exit booleans aligned with bars."""
