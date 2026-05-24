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
# 505 S&P 500 constituents, daily OHLCV, 2013-02-08 .. 2018-02-07 (5y panel).
SP500_5YR_URL = "https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv"
# Federal Reserve H.10 daily USD exchange rates, long format, 1971 .. present.
FX_DAILY_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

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


def fetch_sp500_5yr() -> pd.DataFrame:
    """Wide daily *close* panel (ts x ticker) for S&P 500 constituents.

    Source: ``plotly/datasets/all_stocks_5yr.csv`` (Feb 2013 → Feb 2018).
    This is a real US equity panel — the traditional-market anchor that the
    crypto-only sources (coinmetrics) cannot provide. UTC-indexed.
    """
    cache = CACHE_DIR / "sp500_5yr_close.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SP500_5YR_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df = df[["date", "close", "Name"]].dropna()
    df["date"] = pd.to_datetime(df["date"], utc=True)
    wide = df.pivot_table(index="date", columns="Name", values="close")
    wide.index.name = "ts"
    wide = wide.sort_index()
    wide.to_parquet(cache)
    return wide


def fetch_fx_daily() -> pd.DataFrame:
    """Wide daily exchange-rate panel (ts x country) — units of foreign
    currency per USD, Federal Reserve H.10. UTC-indexed.

    A second traditional market spanning the modern regimes (2020-2025) that
    the equity panel (which ends in 2018) does not reach.
    """
    cache = CACHE_DIR / "fx_daily.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_DAILY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["Date"] = pd.to_datetime(df["Date"], utc=True)
    wide = df.pivot_table(index="Date", columns="Country", values="Exchange rate")
    wide.index.name = "ts"
    wide = wide.sort_index()
    wide.to_parquet(cache)
    return wide


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
