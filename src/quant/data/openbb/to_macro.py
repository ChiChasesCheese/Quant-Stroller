"""Map OpenBB economy/FRED frames to ``MACRO_COLS``."""

from __future__ import annotations

import pandas as pd

from quant.data.macro.base import MACRO_COLS, empty_series


def to_macro(raw: pd.DataFrame, *, series_id: str) -> pd.DataFrame:
    """Normalize a single-series OpenBB/FRED frame to long-format macro records."""
    if raw is None or raw.empty:
        return empty_series()
    df = raw.copy()
    df.columns = [str(c).lower() for c in df.columns]
    date_col = next((c for c in ("date", "timestamp", "datetime") if c in df.columns), None)
    value_col = next(
        (c for c in ("value", "close", "level", series_id.lower()) if c in df.columns),
        None,
    )
    if date_col is None or value_col is None:
        raise ValueError(
            f"OpenBB macro frame for {series_id!r} missing date/value columns; "
            f"got {list(df.columns)}"
        )
    out = pd.DataFrame(
        {
            "series_id": series_id,
            "date": pd.to_datetime(df[date_col], utc=True),
            "value": pd.to_numeric(df[value_col], errors="coerce"),
        }
    ).dropna(subset=["date", "value"])
    return out.sort_values(["series_id", "date"]).reset_index(drop=True)[MACRO_COLS]
