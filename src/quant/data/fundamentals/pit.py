"""Point-in-time alignment of long-format fundamentals onto a trading-date axis.

For each ticker and date d, the value is the one last *filed on or before* d
(forward-filled until the next filing). This is the hard PIT invariant: a value is
never visible before its filed_date — so a strategy reading the panel only ever
sees what was public."""

from __future__ import annotations

import pandas as pd


def first_announced(records: pd.DataFrame) -> pd.DataFrame:
    """Collapse each period to its FIRST public report (earliest filed_date).

    Event-driven signals like PEAD trade the *surprise* in the initial print, not
    later 10-K/10-K-A restatements of the same period — so keep the earliest filing
    per (ticker, concept, period_start, period_end)."""
    return (
        records.sort_values("filed_date")
        .drop_duplicates(subset=["ticker", "concept", "period_start", "period_end"], keep="first")
        .reset_index(drop=True)
    )


def select_duration(records: pd.DataFrame, *, min_days: int, max_days: int) -> pd.DataFrame:
    """Keep flow facts whose period length (period_end - period_start) falls in
    [min_days, max_days], plus all instant facts (no period_start, e.g. balance-sheet
    items). Flow concepts like NetIncomeLoss report the same period_end at several
    durations (quarter / half / nine-month / annual); mixing them is meaningless, so
    a factor must pick one — e.g. min_days=300, max_days=400 for annual."""
    dur = (records["period_end"] - records["period_start"]).dt.days
    keep = records["period_start"].isna() | dur.between(min_days, max_days)
    return records[keep].reset_index(drop=True)


def as_of_panel(
    records: pd.DataFrame, dates: pd.DatetimeIndex, concept: str, *, mode: str = "last_known"
) -> pd.DataFrame:
    if mode != "last_known":
        raise ValueError(f"mode {mode!r} not supported in v1 (only 'last_known')")
    sub = records[records["concept"] == concept]
    cols: dict[str, pd.Series] = {}
    for ticker, g in sub.groupby("ticker"):
        # value effective from each filing date = that filing's latest reported period
        g = g.sort_values(["filed_date", "period_end"])
        eff = g.groupby("filed_date")["value"].last()
        eff.index = pd.DatetimeIndex(eff.index)
        merged = eff.reindex(eff.index.union(dates)).sort_index().ffill()
        cols[str(ticker)] = merged.reindex(dates)
    if not cols:
        return pd.DataFrame(index=dates)
    return pd.DataFrame(cols, index=dates)[sorted(cols)]
