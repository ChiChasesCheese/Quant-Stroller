"""Reader for the shared EODHD earnings calendar — contract ``us.calendar_earnings``.

xch's mirror keeps ``calendar/earnings/earnings_<yyyy>_<mmdd>.parquet`` (EODHD
``/calendar/earnings`` pulled in rolling windows; 2015 →). We read it, never write it. This is
the one place that knows the file layout, so research never globs the mirror
(``tests/data/test_layer_discipline.py``).

Normalization: ``code`` is split into the EODHD code and its exchange suffix (``AAPL.US`` →
``AAPL`` / ``US``; ``GIG_old.US`` keeps the ``_old`` entity marker, matching the raw zone);
rows repeated across overlapping pull windows are de-duplicated on (code, exchange,
report_date), keeping the last file's (the latest revision); ``timing`` is ``BeforeMarket`` /
``AfterMarket`` or ``None`` when the vendor does not say; ``surprise`` is EODHD's ``percent``
(EPS actual vs estimate, %), NaN where there was no estimate.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.shared_intraday import shared_eodhd_root

COLS = ["code", "exchange", "report_date", "period_end", "timing", "actual", "estimate", "surprise"]


def shared_earnings_calendar(
    *, country: str | None = "US", root: Path | str | None = None
) -> pd.DataFrame:
    """Every archived earnings row (optionally one exchange suffix), one row per report."""
    files = sorted((shared_eodhd_root(root) / "calendar" / "earnings").glob("earnings_*.parquet"))
    if not files:
        return pd.DataFrame({c: pd.Series(dtype="object") for c in COLS})
    raw = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    parts = raw["code"].astype(str).str.rsplit(".", n=1, expand=True)
    code = parts[0]
    exch = parts[1] if parts.shape[1] > 1 else pd.Series(None, index=raw.index)
    out = pd.DataFrame(
        {
            "code": code,
            "exchange": exch,
            "report_date": pd.to_datetime(raw["report_date"], errors="coerce"),
            "period_end": pd.to_datetime(raw["date"], errors="coerce"),
            "timing": raw["before_after_market"].where(
                raw["before_after_market"].isin(["BeforeMarket", "AfterMarket"]), None
            ),
            "actual": pd.to_numeric(raw["actual"], errors="coerce"),
            "estimate": pd.to_numeric(raw["estimate"], errors="coerce"),
            "surprise": pd.to_numeric(raw["percent"], errors="coerce"),
        }
    )
    out.loc[out["estimate"].isna(), "surprise"] = float("nan")
    out = out.dropna(subset=["report_date"])
    out = out.drop_duplicates(subset=["code", "exchange", "report_date"], keep="last")
    if country is not None:
        out = out[out["exchange"] == country]
    return out.sort_values(["report_date", "code"]).reset_index(drop=True)[COLS]
