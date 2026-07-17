"""FactorReturnSource abstract base + the long-format record contract.

A factor-return record is keyed by ``(factor_id, date)`` and carries a single
``ret`` — the period total return of a *zero-cost, self-financing factor
portfolio* (a long/short spread such as HML or a market-excess return such as
MKT), expressed as a **decimal** (0.012 = +1.2%), not percent.

This is the return-series twin of :mod:`quant.data.macro` (which carries a
``value`` *level*). Factor returns are, like macro series, the cleanest possible
time series — no OHLC, no PIT/as-reported versioning — so the family mirrors the
macro stack one-for-one: ``FactorReturnSource`` (vendor adapters) ->
``FactorReturnStore`` (git-friendly CSV) -> ``load_factors`` (cache-first).

``factor_id`` is the *canonical* id from :mod:`quant.data.factors.catalog`
(``MKT``, ``SMB``, ``HML``, ...), never a vendor column label — adapters translate."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

FACTOR_COLS = ["factor_id", "date", "ret"]


def empty_factors() -> pd.DataFrame:
    return pd.DataFrame(columns=FACTOR_COLS)


class FactorReturnSource(ABC):
    """Vendor-agnostic factor-return interface.

    ``fetch`` returns a long-format DataFrame with columns :data:`FACTOR_COLS`,
    one row per ``(factor_id, date)``, ``ret`` a decimal period return, ``date``
    tz-aware UTC and sorted ascending. Unknown / unsupported factor ids are
    silently skipped (not an error) so a composite source can fall back."""

    name: str = "base"

    @abstractmethod
    def fetch(
        self,
        factor_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """Long-format factor-return records (columns = :data:`FACTOR_COLS`) in [start, end]."""
