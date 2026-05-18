"""Single-name US equity OHLC fetcher from the FarhanAli97 github mirror.

Data window: ~1980-2024-11-29 (different start dates per ticker).
The CSV columns are ``Date,Open,High,Low,Close,Volume`` with the date in
ISO format plus a ``-05:00`` timezone suffix (Eastern Time). We parse,
convert to UTC, and synthesize the standard bars layout.

These series are useful as a *cross-asset robustness check* for any
strategy that's primarily validated on FX --- the FarhanAli97 dataset
stops 2024-11-29 so it's not a full match to the 2019-2026 FX window,
but it gives ~6 years of high-quality daily US equity OHLC.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

_UA = {"User-Agent": "Mozilla/5.0"}

# Map shortname -> raw URL of the FarhanAli97 CSV.
_URLS = {
    "AAPL": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
        "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
    ),
    "MSFT": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024/main/"
        "Microsoft%20(MSFT)%20From%201986%20To%20Dec-2024.csv"
    ),
    "NVDA": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "NVIDIA-NVDA-Stock-Data-1999-to-December-2024/main/"
        "NVIDIA%20(NVDA)%20From%201999%20To%20Dec-2024.csv"
    ),
    "AMZN": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Amazon-AMZN-Stock-Data-1997-to-December-2024/main/"
        "Amazon%20(AMZN)%20From%201997%20To%20Dec-2024.csv"
    ),
    "GOOG": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "GOOGLE-GOOG-From-Aug-2004-To-Nov-2024/main/"
        "GOOGLE%20(GOOG)%20From%20Aug-2004%20To%20Nov-2024.csv"
    ),
    "META": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Meta-Platforms-META-Stock-Data-2012-to-December-2024/main/"
        "META%20From%202012%20To%20Dec-2024.csv"
    ),
    "INTC": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Intel-INTC-Stock-Data-1971-to-December-2024/main/"
        "Intel%20(INTC)%20From%201971%20To%20Dec-2024.csv"
    ),
    "ADBE": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Adobe-ADBE-Stock-Data-1986-to-December-2024/main/"
        "Adobe%20(ADBE)%20From%201986%20To%20Dec-2024.csv"
    ),
    "CRM": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Salesforce-CRM-Stock-Data-2004-to-December-2024/main/"
        "Salesforce%20(CRM)%20From%202004%20To%20Dec-2024.csv"
    ),
    "TSLA": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Tesla-TSLA-Stock-Data-2010-to-December-2024/main/"
        "Tesla%20(TSLA)%20From%202010%20To%20Dec-2024.csv"
    ),
}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def fetch_stock(ticker: str) -> pd.DataFrame:
    """Fetch a single-name OHLC series. Returns a bars-style DataFrame."""
    if ticker not in _URLS:
        raise KeyError(f"unknown ticker {ticker!r}; known = {sorted(_URLS)}")
    cache = CACHE_DIR / f"STOCK_{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(_URLS[ticker])
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    # Date is "2024-11-29 00:00:00-05:00" -- pandas parses with tz, then
    # convert to UTC.
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df = df.rename(
        columns={"Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"}
    )
    df = (
        df[["ts", "open", "high", "low", "close", "volume"]]
        .sort_values("ts")
        .reset_index(drop=True)
    )
    df["volume"] = df["volume"].astype(float)
    df.to_parquet(cache)
    return df


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
