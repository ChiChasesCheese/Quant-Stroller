"""PIT alignment and research panels (track A: delta-SI / days-to-cover; track B:
short-volume-ratio).

Panel convention: the index is trading days (naive date), and "a value on date d" means **it was
publicly known before the close of d**. Semi-monthly short interest is published at 16:00 ET on
the publication date, so a value is visible from the publication date (inclusive); being visible
earlier is a violation (hard semantics of :func:`pit_align`, pinned by tests). The further lag
from signal to fill is the backtest engine's job (VectorEngine does ``signal.shift(1)``
internally).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def pit_align(
    events: pd.DataFrame,
    index: pd.DatetimeIndex,
    *,
    value_col: str,
    date_col: str = "publication_date",
    symbol_col: str = "symbol",
) -> pd.DataFrame:
    """Event table -> (index x symbol) panel: each value is visible from the first index day on or
    after ``date_col`` and is ffilled until the same symbol's next release overrides it. Always
    NaN before the release date (no lookahead)."""
    idx = pd.DatetimeIndex(index).sort_values()
    wide = events.pivot_table(
        index=date_col, columns=symbol_col, values=value_col, aggfunc="last"
    ).sort_index()
    # Each release date -> first index slot >= it; releases after the last index day are dropped
    pos = idx.searchsorted(wide.index.to_numpy(), side="left")
    keep = pos < len(idx)
    out = pd.DataFrame(np.nan, index=idx, columns=wide.columns)
    # Several releases in one slot (sparse index): the last wins; sequential assignment does this
    for p, (_, row) in zip(pos[keep], wide.loc[keep].iterrows(), strict=True):
        out.iloc[p] = row.combine_first(out.iloc[p])
    return out.ffill()


def short_volume_ratio_panel(short_volume: pd.DataFrame) -> pd.DataFrame:
    """Reg SHO long table -> (date x symbol) short-volume-ratio panel (flow share, 0~1).

    Note: daily short volume is a **flow** (shares sold short that day), not the short-interest
    **stock**; it also includes market-maker short sales, so the level is mechanically high
    (~40-50%). Use relative values / z-scores cross-sectionally, not absolute levels.
    """
    sv = short_volume.pivot_table(index="date", columns="symbol", values="short_volume")
    tv = short_volume.pivot_table(index="date", columns="symbol", values="total_volume")
    return (sv / tv).where(tv > 0)
