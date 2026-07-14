"""Daily funding panels off the normalized long frame — interval-regime aware.

Binance mixes funding regimes (8h standard, 4h/1h on volatile listings, and
per-symbol regime SWITCHES over time), so any annualization must scale each
event by its own ``interval_hours`` — ``8760 / interval_hours`` events per
year — never a hard-coded ``3x365``.

PIT note: a funding print at ``funding_time`` is the SETTLEMENT of the period
that just ended — it is known at that instant, not before. A daily panel row
for date D aggregates the events that settled during D (UTC), i.e. everything
in the row is known by D's close. A signal formed on row D may therefore earn
returns from D+1 on — exactly the one-bar shift ``run_experiment``'s engine
applies to every signal, so the harness path is causal without an extra manual
shift ("the signal uses the PREVIOUS period's funding" happens there). Any
hand-rolled PnL outside the harness must shift once itself.
"""

from __future__ import annotations

import pandas as pd

HOURS_PER_YEAR = 8760.0


def _dates(df: pd.DataFrame) -> pd.Series:
    return df["funding_time"].dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()


def annualized_funding(funding: pd.DataFrame) -> pd.DataFrame:
    """Date x symbol panel of annualized funding: per-event ``rate x (8760 / interval_hours)``,
    averaged over the events that settled that UTC day."""
    df = funding.assign(
        date=_dates(funding),
        ann=funding["funding_rate"] * (HOURS_PER_YEAR / funding["interval_hours"]),
    )
    return df.pivot_table(index="date", columns="symbol", values="ann", aggfunc="mean").sort_index()


def daily_funding_sum(funding: pd.DataFrame) -> pd.DataFrame:
    """Date x symbol panel of the day's REALIZED funding accrual: plain sum of the
    day's settled events (no scaling — this is the PnL a 1x short-perp books)."""
    df = funding.assign(date=_dates(funding))
    return df.pivot_table(
        index="date", columns="symbol", values="funding_rate", aggfunc="sum"
    ).sort_index()
