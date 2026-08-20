"""Intraday session-leg decomposition — building block for intraday momentum.

Splits each trading day's intraday bars into two legs around an ``open_minutes``
mark after the session open:

- ``r_first`` — return from the day's open to the mark (the *predictor*, known at
  the mark).
- ``r_rest``  — return from the mark to the day's close (the *tradeable* leg,
  realized strictly after the decision).

This is the decomposition behind market intraday momentum (Gao-Han-Li-Zhou 2018):
take ``sign(r_first)`` at the mark, earn ``r_rest``. Days are grouped by UTC date,
so for 24/7 crypto the "open" is the 00:00 bar (a fixed daily anchor)."""

from __future__ import annotations

import pandas as pd


def session_legs(bars: pd.DataFrame, *, open_minutes: int = 30) -> pd.DataFrame:
    """Per-day ``[r_first, r_rest]`` from intraday OHLCV bars for one symbol.

    ``bars`` has columns ``[ts, open, high, low, close, volume]`` (or a ts index).
    A day with no bar at/after ``open + open_minutes`` is skipped. Indexed by the
    (UTC) session date."""
    df = bars.set_index("ts") if "ts" in bars.columns else bars
    df = df.sort_index()
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for day, g in df.groupby(df.index.normalize()):
        g = g.sort_index()
        open_time = g.index[0]
        mark = g.index >= open_time + pd.Timedelta(minutes=open_minutes)
        if not mark.any():
            continue
        open_px = float(g["open"].iloc[0])
        mark_px = float(g.loc[mark, "close"].iloc[0])
        close_px = float(g["close"].iloc[-1])
        if open_px <= 0 or mark_px <= 0:
            continue
        rows[day] = {"r_first": mark_px / open_px - 1.0, "r_rest": close_px / mark_px - 1.0}
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()
