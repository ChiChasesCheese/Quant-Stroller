"""Daily US-equity OHLC loader for the agent sandbox.

The sandbox allowlist blocks Yahoo, Stooq, Alpaca data, and the GitHub
API — but it does pass through ``raw.githubusercontent.com``. Two public
GitHub-hosted CSV datasets work from inside this allowlist and cover the
window the task brief requires (≥5 years through 2026):

  - ``willhjw/big_movers``: daily OHLC for SPY (2000-2026, Yahoo-style
    ``DateTime,Open,High,Low,Close,Volume`` CSV) plus a per-stock
    ``collected_stocks/{ticker}.csv`` directory containing daily OHLC
    for some large-caps including AAPL, AMZN, GOOGL, META, NVDA.
  - ``ejtraderLabs/historical-data``: daily OHLC for major forex pairs
    including EUR/USD from 2012-12 through ~present, columns are
    ``Date,open,high,low,close,tick_volume``.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent
runs do not re-pull. Delete the parquet to force a re-fetch.

This loader is a sibling of ``research/data_loader.py`` (which pulls
crypto from coinmetrics + VIX from datasets/finance-vix); it is kept
separate so neither pulls in the other's HTTP failure modes.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
EQUITY_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main/collected_stocks/"
FX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main/"

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def _normalize_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """Project an arbitrary OHLC DataFrame to the project's canonical schema:
    ``[ts, open, high, low, close, volume]`` with ts as a UTC-aware
    DatetimeIndex sorted ascending."""
    df = df.copy()
    df.columns = [c.lower().strip() for c in df.columns]
    if "datetime" in df.columns and "date" not in df.columns:
        df = df.rename(columns={"datetime": "date"})
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if "volume" not in df.columns:
        df["volume"] = 0.0
    else:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    return df


def fetch_spy() -> pd.DataFrame:
    """SPY daily OHLC from willhjw/big_movers. Range 2000-01 → 2026-03."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    # Format: "DateTime,Open,High,Low,Close,Volume" with m/d/Y dates
    df = pd.read_csv(io.BytesIO(raw))
    df["DateTime"] = pd.to_datetime(df["DateTime"], format="%m/%d/%Y")
    df = _normalize_ohlc(df.rename(columns={"DateTime": "date"}))
    df.to_parquet(cache)
    return df


def fetch_equity(ticker: str) -> pd.DataFrame:
    """Daily OHLC for a single US large-cap ticker from willhjw/big_movers's
    ``collected_stocks/`` directory. Confirmed-good tickers: AAPL, AMZN,
    GOOGL, META, NVDA. Tickers outside that list will 404."""
    cache = CACHE_DIR / f"{ticker.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{EQUITY_BASE}{ticker.upper()}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # The CSV has an unused index column; drop it.
    if "unnamed: 0" in [c.lower() for c in df.columns]:
        df = df.drop(columns=[df.columns[0]])
    df = _normalize_ohlc(df)
    df.to_parquet(cache)
    return df


def fetch_fx_daily(pair: str) -> pd.DataFrame:
    """Daily OHLC for a major forex pair. ``pair`` examples: ``EURUSD``,
    ``USDJPY``, ``GBPUSD``. Returns OHLC in the source's native
    (1e5-scaled) units; the strategy is scale-invariant so this is fine
    for backtesting, but absolute price levels should not be compared
    across sources without care.
    """
    pair = pair.upper()
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{FX_BASE}{pair}/{pair}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df = _normalize_ohlc(df.rename(columns={"tick_volume": "volume"}))
    df.to_parquet(cache)
    return df


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
