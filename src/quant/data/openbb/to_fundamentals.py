"""Map OpenBB fundamental frames to RECORD_COLS — explicit non-PIT by default."""

from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.base import RECORD_COLS, empty_records


class OpenBBPitForbiddenError(ValueError):
    """Raised when a caller tries to treat OpenBB fundamentals as PIT without filed_date."""


def assert_not_production_pit(*, pit: bool, has_filed_date: bool) -> None:
    """Hard gate: OpenBB fundamentals may not be marked production PIT without filed_date."""
    if pit and not has_filed_date:
        raise OpenBBPitForbiddenError(
            "OpenBB fundamentals cannot be marked pit=True without a reliable "
            "filed_date column; use EdgarFundamentalSource for PIT production."
        )


def to_fundamentals(
    raw: pd.DataFrame,
    *,
    ticker: str,
    concept: str,
    allow_missing_filed_date: bool = True,
) -> pd.DataFrame:
    """Best-effort long records. Missing ``filed_date`` → NaT (exploration only)."""
    if raw is None or raw.empty:
        return empty_records()
    df = raw.copy()
    df.columns = [str(c).lower() for c in df.columns]
    value_col = next(
        (c for c in ("value", "amount", concept.lower()) if c in df.columns),
        None,
    )
    if value_col is None:
        raise ValueError(f"OpenBB fundamental frame missing value column; got {list(df.columns)}")
    if "period_end" in df.columns:
        period_end = df["period_end"]
    elif "period_ending" in df.columns:
        period_end = df["period_ending"]
    else:
        period_end = df.get("date")
    if period_end is None:
        raise ValueError("OpenBB fundamental frame missing period_end/period_ending/date")
    filed = df["filed_date"] if "filed_date" in df.columns else pd.NaT
    has_filed = "filed_date" in df.columns and df["filed_date"].notna().any()
    if not has_filed and not allow_missing_filed_date:
        raise OpenBBPitForbiddenError("filed_date required when allow_missing_filed_date=False")
    out = pd.DataFrame(
        {
            "ticker": ticker,
            "cik": df["cik"] if "cik" in df.columns else pd.NA,
            "concept": concept,
            "period_start": df["period_start"] if "period_start" in df.columns else pd.NaT,
            "period_end": pd.to_datetime(period_end, utc=True, errors="coerce"),
            "filed_date": pd.to_datetime(filed, utc=True, errors="coerce"),
            "value": pd.to_numeric(df[value_col], errors="coerce"),
            "form": df["form"] if "form" in df.columns else pd.NA,
            "unit": df["unit"] if "unit" in df.columns else pd.NA,
        }
    ).dropna(subset=["period_end", "value"])
    return out.reset_index(drop=True)[RECORD_COLS]
