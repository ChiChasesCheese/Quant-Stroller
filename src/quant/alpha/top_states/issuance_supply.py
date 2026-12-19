"""Issuance/IPO-supply top-state (top-escape signal #4, qs-tp2).

Super-IPO queue draining liquidity: a cluster of new equity supply at the highs drains the last
marginal liquidity. The primitive is
:func:`quant.data.issuance.pit.issuance_intensity_z` — trailing z-score of the
EDGAR S-1/424B filing count, PIT death line ``filing_date < t`` — mapped here
onto the ``TopOverlay`` contract: a linear ramp from ``z_on`` (state 0, supply
normal) to ``z_full`` (state 1, supply blitz / stand down).

Pre-declared GUARD (spec): issuance clusters *because* the market is high, so
this state must beat a plain market-at-N-month-high baseline through the same
overlay gate or it is that baseline in a costume -> REJECT.
"""

from __future__ import annotations

import pandas as pd

from quant.data.issuance.pit import issuance_intensity_z


def issuance_supply_state(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window_days: int = 90,
    baseline_days: int = 756,
    z_on: float = 1.0,
    z_full: float = 3.0,
    forms: frozenset[str] | None = None,
) -> pd.Series:
    """``(dates,)`` state in [0,1]: 0 while supply is normal, 1 in a supply blitz."""
    z = issuance_intensity_z(
        records, dates, window_days=window_days, baseline_days=baseline_days, forms=forms
    )
    state = ((z - z_on) / (z_full - z_on)).clip(0.0, 1.0)
    return state.rename("issuance_supply_state")
