"""Level-based macro reconciliation (yields / indices).

Price-style returns reconciliation over-flags tiny yield moves; this module
compares **levels** (Pearson corr, scale ratio, relative+floor divergent share)
and emits the warehouse-monitor cross-validation dict shape used by
``research/xsource_macro_reconcile.py``.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from quant.data.macro.base import MACRO_COLS


def levels_from_macro(df: pd.DataFrame, series_id: str) -> pd.Series:
    """Extract a date-indexed level series from a long ``MACRO_COLS`` frame."""
    if df is None or df.empty:
        return pd.Series(dtype="float64")
    missing = [c for c in MACRO_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"macro frame missing column(s): {', '.join(missing)}")
    sub = df.loc[df["series_id"].astype(str) == series_id, ["date", "value"]].copy()
    if sub.empty:
        return pd.Series(dtype="float64")
    dates = pd.to_datetime(sub["date"], utc=True).dt.date
    return pd.Series(sub["value"].astype(float).to_numpy(), index=dates)


def reconcile_macro_levels(
    symbol: str,
    canonical: pd.Series,
    corroborator: pd.Series,
    *,
    corroborator_name: str = "openbb_fred",
    rel_threshold: float = 0.02,
    abs_floor: float = 0.05,
    min_overlap: int = 20,
    corr_fail: float = 0.98,
    scale_lo: float = 0.9,
    scale_hi: float = 1.1,
    max_divergent_share: float = 0.02,
) -> dict[str, Any]:
    """Reconcile two level series for the same economic quantity.

    ``scale_ratio`` catches the Yahoo ``^TNX`` x10 class vs FRED/EODHD percent yields.
    """
    idx = canonical.index.intersection(corroborator.index)
    a2 = canonical.loc[idx].astype(float)
    b2 = corroborator.loc[idx].astype(float)
    n = len(idx)
    corr = float(a2.corr(b2)) if n >= min_overlap else float("nan")
    absdiff = (a2 - b2).abs()
    threshold = (b2.abs() * rel_threshold).clip(lower=abs_floor)
    divergent = absdiff[absdiff > threshold]
    if n:
        b_tail = float(b2.tail(min(60, n)).mean())
        a_tail = float(a2.tail(min(60, n)).mean())
        scale = a_tail / b_tail if b_tail else float("nan")
    else:
        scale = float("nan")
    verdict = "ok"
    scale_ok = scale == scale and scale_lo < scale < scale_hi
    corr_ok = corr == corr and corr >= corr_fail
    if n < min_overlap or not corr_ok or not scale_ok or len(divergent) > n * max_divergent_share:
        verdict = "fail"
    return {
        "symbol": symbol,
        "corroborator": corroborator_name,
        "verdict": verdict,
        "correlation": round(corr, 5) if corr == corr else None,
        "max_abs_diff": round(float(absdiff.max()), 4) if n else None,
        "scale_ratio": round(scale, 3) if scale == scale else None,
        "n_overlap": n,
        "n_divergent": len(divergent),
        "divergent_dates": [str(d) for d in list(divergent.index)[:3]],
    }
