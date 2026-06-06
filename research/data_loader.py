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

# US-equity daily OHLCV mirror. The MarcusJMyrick QSE repo contains
# yfinance-derived CSVs for SPY/AAPL/MSFT/GOOG covering 1999-11 to mid-2025
# (~26 years), which is the longest reachable window from inside this
# sandbox's `raw.githubusercontent.com`-only allowlist. Columns are
# ``,open,high,low,close,volume`` with the first column being the date.
QSE_BASE = (
    "https://raw.githubusercontent.com/MarcusJMyrick/Quantitative-Strategy-Engine-QSE-/main/data"
)
QSE_TICKERS = ("SPY", "AAPL", "MSFT", "GOOG")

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


def fetch_us_stock(ticker: str) -> pd.DataFrame:
    """Daily OHLCV for a US-listed ticker, via the QSE github mirror.

    Returns the standard bar frame ``[ts, open, high, low, close, volume]``
    with UTC-aware timestamps. Adjustments (splits/dividends) follow whatever
    the source CSV provides — close-to-close adjustment factors are baked
    in; intraday OHLC is not adjusted (this matters for path-dependent
    strategies but not for daily-close mean-reversion / momentum).
    """
    if ticker.upper() not in QSE_TICKERS:
        raise ValueError(f"ticker {ticker!r} not in QSE mirror; available: {QSE_TICKERS}")
    sym = ticker.upper()
    cache = CACHE_DIR / f"{sym}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{QSE_BASE}/raw_{sym}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # First column is unnamed date column in the QSE files.
    date_col = df.columns[0]
    df = df.rename(columns={date_col: "ts"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    keep = ["ts", "open", "high", "low", "close", "volume"]
    df = df[keep].sort_values("ts").reset_index(drop=True)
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
