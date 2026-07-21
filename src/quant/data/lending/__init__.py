"""Securities lending / HTB (hard-to-borrow) PIT panels (qs-1yp.12 / G5.6).

Strategy-level ``borrow_bps`` already exists; this package is the **data axis** —
vendor events → PIT wide panels. No live vendor required for tests.
"""

from __future__ import annotations

import pandas as pd

from quant.data.shortdata.panels import pit_align


def pit_lending_panel(
    events: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    value_col: str = "borrow_fee_bps",
    symbol_col: str = "symbol",
    asof_col: str = "asof_date",
) -> pd.DataFrame:
    """Align lending events onto a trading grid with no lookahead.

    Delegates to :func:`quant.data.shortdata.panels.pit_align` (same PIT contract as
    FINRA short interest): a value is visible on/after ``asof_date``, then ffilled.
    """
    if events.empty:
        return pd.DataFrame(index=dates)
    return pit_align(
        events,
        dates,
        value_col=value_col,
        date_col=asof_col,
        symbol_col=symbol_col,
    )


def borrow_cost_bps(panel: pd.DataFrame | None) -> pd.DataFrame | None:
    """Strategy helper: return panel as borrow cost, or None to skip when missing."""
    if panel is None or panel.empty:
        return None
    return panel
