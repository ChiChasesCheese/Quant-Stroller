"""FOMC-cycle factor: the Cieslak-Morse-Vissing-Jorgensen (2019) signal
computed for a bars DataFrame.

For each bar (rows keyed by ``bars["ts"]`` in UTC), returns a numeric Series
that is 1.0 in "even" cycle weeks (weeks 0, 2, 4 after an FOMC announcement)
and 0.0 in "odd" or undefined weeks. This is a Factor primitive; the
``FOMCCycleEquity`` strategy in ``quant.strategy.fomc_cycle`` translates
the state into entry/exit events.

References
----------
Cieslak, Morse, Vissing-Jorgensen (2019) "Stock Returns over the FOMC Cycle",
Journal of Finance 74(5): 2201-2248.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor
from quant.alpha.fomc_calendar import is_even_week


class FOMCCycleEven(Factor):
    """Return 1.0 on even FOMC-cycle weeks (0, 2, 4), 0.0 otherwise.

    Reads ``bars["ts"]`` — a UTC-timezone-aware timestamp column — as the
    trading calendar; no lookahead by construction (the cycle week for day
    t is determined only by FOMC announcement dates on or before t and the
    scheduled next FOMC date, which is always publicly known in advance).
    """

    name: str = "fomc_cycle_even"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        ts = pd.DatetimeIndex(bars["ts"])
        even = is_even_week(ts)
        # Ensure the result aligns with the input row order (not sorted).
        even = even.astype(float)
        even.index = ts
        # Return aligned to bars' index (which may be a plain RangeIndex).
        return pd.Series(even.to_numpy(), index=bars.index, name=self.name, dtype=float)


__all__ = ["FOMCCycleEven"]
