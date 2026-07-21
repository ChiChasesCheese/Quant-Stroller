"""Optional tick / LOB microstructure seam — **not** the bars SoT.

Propshop opt-in for HF-style microstructure (G5.5). Default research path remains
``raw → bars → panel`` via :class:`~quant.data.base.DataSource` + ``ingest``.
``TickLobSource.is_sot`` is always ``False``; this package is never registered in
:data:`quant.data.ingest._SOURCE_BUILDERS`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import ClassVar

import pandas as pd

from quant.core.symbols import Symbol

# Trade prints (tape). ``side`` is aggressor: B / S / U (unknown).
TICK_COLS = ["ts", "price", "size", "side"]

# Top-of-book (L1) snapshots. Deeper books can add ``level`` later without
# breaking L1 callers that select these columns.
LOB_COLS = ["ts", "bid_px", "bid_sz", "ask_px", "ask_sz"]


def empty_ticks() -> pd.DataFrame:
    return pd.DataFrame(columns=TICK_COLS)


def empty_lob() -> pd.DataFrame:
    return pd.DataFrame(columns=LOB_COLS)


class TickLobSource(ABC):
    """Vendor-agnostic tick + LOB reader.

    Returned frames use UTC ``ts``, ascending sort, and the canonical column
    lists above. This ABC is a **parallel typed family** to :class:`DataSource`
    (OHLCV bars) — it does not replace or extend ``fetch_bars``.
    """

    name: str = "base"
    is_sot: ClassVar[bool] = False

    @abstractmethod
    def fetch_ticks(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """Trade prints in ``[start, end]`` (inclusive), columns = TICK_COLS."""

    @abstractmethod
    def fetch_lob(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """LOB snapshots in ``[start, end]`` (inclusive), columns = LOB_COLS."""
