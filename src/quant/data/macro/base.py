"""MacroSource abstract base + the long-format record contract.

A macro record is keyed by ``(series_id, date)`` and carries a single ``value``.
``series_id`` is the *canonical* id from :mod:`quant.data.macro.catalog`
(``UST10Y``, ``VIX``, ...), not a vendor symbol — adapters translate."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

MACRO_COLS = ["series_id", "date", "value"]


def empty_series() -> pd.DataFrame:
    return pd.DataFrame(columns=MACRO_COLS)


class MacroAccessError(RuntimeError):
    """A macro endpoint exists but the current data plan is not entitled to it.

    Raised by the paved-but-dormant indicator source (GDP / unemployment /
    economic-calendar) so that flipping the plan on later is a one-line change,
    not a new integration."""


class MacroSource(ABC):
    """Vendor-agnostic macro time-series interface.

    ``fetch`` returns a long-format DataFrame with columns :data:`MACRO_COLS`,
    one row per ``(series_id, date)``, ``date`` tz-aware UTC and sorted ascending.
    Unknown / unsupported series are silently skipped (not an error) so a
    composite source can fill the gap from a fallback."""

    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        series_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """Long-format macro records (columns = :data:`MACRO_COLS`) in [start, end]."""
