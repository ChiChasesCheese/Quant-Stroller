"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The two free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.

These files cover at least 2018→present, which is the 5-year horizon the
task requires. SPY / AAPL daily OHLC could not be fetched within the
sandbox; this constraint is recorded under research/meta/.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"

# Sandbox allows only raw.githubusercontent.com. The two committed-CSV repos
# below give us actual US equity daily OHLC inside that allowlist:
#   - SPY from ``willhjw/big_movers`` (2000-06 → 2025-09, ~6.5k rows, %m/%d/%Y)
#   - AAPL from ``FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024``
#     (1980-12 → 2024-11, ~11k rows, ISO with TZ suffix)
# Together they cover both an index ETF and a single name across multiple
# regimes (2008, 2020, 2022) — the minimum for a defensible traditional-
# market validation under the task spec.
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
AAPL_URL = (
    "https://raw.githubusercontent.com/"
    "FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
    "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
)

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def fetch_coin(symbol: str) -> pd.DataFrame:
    """Fetch a coinmetrics community-data CSV. Returns OHLC bars (daily, UTC)."""
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        url = f"{COINMETRICS_BASE}/{symbol.lower()}.csv"
        raw = _http_get(url)
        df = pd.read_csv(io.BytesIO(raw))
        ts_col = "time" if "time" in df.columns else "Time"
        if "PriceUSD" not in df.columns:
            raise RuntimeError(f"PriceUSD missing in coinmetrics CSV for {symbol}")
        df = df[[ts_col, "PriceUSD"]].dropna()
        df.columns = ["ts", "close"]
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_vix() -> pd.DataFrame:
    """Daily CBOE VIX OHLC from datasets/finance-vix."""
    cache = CACHE_DIR / "VIX.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(VIX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], format="%m/%d/%Y", utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_spy() -> pd.DataFrame:
    """Daily SPY OHLCV from ``willhjw/big_movers``. mm/dd/YYYY in source."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["datetime"], format="%m/%d/%Y", utc=True)
    df["volume"] = df["volume"].astype(float)
    out = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    out = out.reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_aapl() -> pd.DataFrame:
    """Daily AAPL OHLCV. Source dates carry an ET offset suffix (``-05:00``);
    we normalise to plain UTC midnight bars to match the SPY frame."""
    cache = CACHE_DIR / "AAPL.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(AAPL_URL)
    df = pd.read_csv(io.BytesIO(raw))
    # The Date column already has TZ info; pd.to_datetime preserves it.
    parsed = pd.to_datetime(df["Date"], utc=True)
    # Floor to the day, then re-localise to UTC midnight to make it directly
    # comparable to the SPY ts column. The strategy uses calendar-day boundaries
    # so the wall-clock hour is irrelevant.
    df["ts"] = parsed.dt.tz_convert("UTC").dt.normalize()
    df.columns = [c.lower() if c != "ts" else c for c in df.columns]
    df["volume"] = df["volume"].astype(float)
    out = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    out = out.reset_index(drop=True)
    out.to_parquet(cache)
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
