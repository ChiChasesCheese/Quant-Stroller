"""Market structure ratios — parsers + causal extreme-drift helper (qs-hcm).

Free public stats (CBOE volume/PCR CSVs, CME volume CSV, OKX monthly candles)
become regime features in the macro store. Extreme trailing-z drift is a
research trigger for ``structure_window`` investigation, not a trade signal.
"""

from __future__ import annotations

from io import StringIO
from typing import Any

import numpy as np
import pandas as pd


def parse_cboe_totalpc(text: str) -> pd.DataFrame:
    """Parse CBOE ``totalpc.csv`` (disclaimer header + DATE/CALLS/PUTS/TOTAL/P/C)."""
    lines = text.splitlines()
    header_i = next(i for i, ln in enumerate(lines) if ln.upper().startswith("DATE,"))
    raw = pd.read_csv(StringIO("\n".join(lines[header_i:])))
    cols = {c.strip().upper(): c for c in raw.columns}
    date_c = cols["DATE"]
    calls_c = next(cols[k] for k in cols if k.startswith("CALL"))
    puts_c = next(cols[k] for k in cols if k.startswith("PUT"))
    total_c = cols["TOTAL"]
    pcr_c = next(cols[k] for k in cols if "P/C" in k or k.replace(" ", "") == "PCRATIO")
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(raw[date_c], utc=True, errors="coerce").dt.normalize(),
            "calls": pd.to_numeric(raw[calls_c], errors="coerce"),
            "puts": pd.to_numeric(raw[puts_c], errors="coerce"),
            "total": pd.to_numeric(raw[total_c], errors="coerce"),
            "pc_ratio": pd.to_numeric(raw[pcr_c], errors="coerce"),
        }
    ).dropna(subset=["date", "total", "pc_ratio"])
    return out.sort_values("date").reset_index(drop=True)


def parse_cboe_daily_options(payload: dict[str, Any], *, as_of: str) -> dict[str, Any]:
    """Extract TOTAL volume + TOTAL PUT/CALL from CBOE daily market_statistics JSON."""
    total = float("nan")
    block = payload.get("SUM OF ALL PRODUCTS") or []
    for row in block:
        if str(row.get("name", "")).upper() == "VOLUME":
            total = float(row.get("total") or float("nan"))
            break
    pcr = float("nan")
    for row in payload.get("ratios") or []:
        if str(row.get("name", "")).upper() == "TOTAL PUT/CALL RATIO":
            pcr = float(row.get("value") or float("nan"))
            break
    return {
        "date": pd.Timestamp(as_of, tz="UTC").normalize(),
        "total": total,
        "pc_ratio": pcr,
    }


def parse_cme_volume_csv(text: str, *, product: str = "ES") -> pd.DataFrame:
    """Parse a simple CME volume CSV: ``date,product,volume`` (fixture-friendly)."""
    if not text.strip():
        return pd.DataFrame(columns=["date", "volume"])
    raw = pd.read_csv(StringIO(text))
    cols = {c.strip().lower(): c for c in raw.columns}
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(raw[cols["date"]], utc=True, errors="coerce").dt.normalize(),
            "product": raw[cols["product"]].astype(str).str.upper(),
            "volume": pd.to_numeric(raw[cols["volume"]], errors="coerce"),
        }
    ).dropna(subset=["date", "volume"])
    frame = frame[frame["product"] == product.upper()]
    return (
        frame[["date", "volume"]].sort_values("date").reset_index(drop=True)
        if not frame.empty
        else pd.DataFrame(columns=["date", "volume"])
    )


def parse_okx_candles(payload: dict[str, Any]) -> pd.DataFrame:
    """OKX ``/api/v5/market/candles`` → ``date`` (bar open, UTC) + ``quote_volume``."""
    rows = payload.get("data") or []
    if not rows:
        return pd.DataFrame(columns=["date", "quote_volume"])
    # [ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]
    out = pd.DataFrame(
        {
            "date": pd.to_datetime([int(r[0]) for r in rows], unit="ms", utc=True).normalize(),
            "quote_volume": pd.to_numeric([r[7] for r in rows], errors="coerce"),
        }
    ).dropna(subset=["date", "quote_volume"])
    return out.sort_values("date").reset_index(drop=True)


def monthly_sum(series: pd.Series) -> pd.Series:
    """Sum a daily series to month-end UTC labels (``freq='ME'``)."""
    s = series.copy()
    s.index = pd.DatetimeIndex(s.index)
    if s.index.tz is None:
        s.index = s.index.tz_localize("UTC")
    else:
        s.index = s.index.tz_convert("UTC")
    return s.resample("ME").sum().replace(0.0, np.nan).dropna()


def structure_ratio(deriv: pd.Series, spot: pd.Series) -> pd.Series:
    """``deriv / spot`` on the intersection of month-end indexes; drop non-positive spot."""
    aligned = pd.concat([deriv.rename("d"), spot.rename("s")], axis=1, join="inner").dropna()
    aligned = aligned[aligned["s"] > 0]
    return (aligned["d"] / aligned["s"]).rename("ratio")


def extreme_structure_drift(
    ratio: pd.Series, *, window: int = 24, z_threshold: float = 2.5
) -> pd.Series:
    """Causal trailing z-score flags (True where |z| ≥ threshold).

    Uses only past values inside a rolling window (no centered window) so a
    spike on month *t* cannot peek at *t+1*. Warm-up rows are False.
    """
    s = ratio.astype(float).sort_index()
    mu = s.rolling(window, min_periods=window).mean().shift(1)
    sd = s.rolling(window, min_periods=window).std(ddof=0).shift(1)
    # Zero historical vol: any deviation from the trailing mean is extreme.
    flat = sd.fillna(np.inf) == 0.0
    z = (s - mu) / sd.replace(0.0, np.nan)
    flags = z.abs() >= z_threshold
    flags = flags | (flat & (s != mu))
    return flags.fillna(False).astype(bool)
