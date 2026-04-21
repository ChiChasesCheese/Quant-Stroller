"""Factor ABC. A Factor maps a bars DataFrame into a numeric Series."""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class Factor(ABC):
    name: str = "factor"

    @abstractmethod
    def compute(self, bars: pd.DataFrame) -> pd.Series:
        """Given a bars DataFrame (columns: ts/open/high/low/close/volume),
        return a pd.Series aligned on the bars index."""

    def __call__(self, bars: pd.DataFrame) -> pd.Series:
        out = self.compute(bars).rename(self.name)
        return out
