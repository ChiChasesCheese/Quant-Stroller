"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
the allowlist are:

  - ``willhjw/big_movers`` — daily OHLCV for SPY (back to 2000) and several
    US large-caps (AAPL, AMZN, GOOGL, NVDA, META, TSLA, NFLX). This is the
    primary equity panel the TSMOM round (2026-06-16) uses.
  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close.
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.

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
BIG_MOVERS_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main"

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def fetch_equity(symbol: str) -> pd.DataFrame:
    """Fetch a daily-OHLCV equity series from ``willhjw/big_movers``.

    The repo splits SPY (top-level "SPY Historical Data.csv", reverse-sorted,
    MM/DD/YYYY) from single stocks (``collected_stocks/<TICKER>.csv``,
    ascending, YYYY-MM-DD, with an unnamed index column). We normalise both
    into the project's canonical ``ts, open, high, low, close, volume`` shape
    with tz-aware UTC timestamps, ascending order, ``ts`` as a column.
    """
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    if symbol == "SPY":
        raw = _http_get(f"{BIG_MOVERS_BASE}/SPY%20Historical%20Data.csv")
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["DateTime"], format="%m/%d/%Y", utc=True)
    else:
        raw = _http_get(f"{BIG_MOVERS_BASE}/collected_stocks/{symbol}.csv")
        df = pd.read_csv(io.BytesIO(raw))
        # Single stocks have a stray "Unnamed: 0" integer index column.
        df = df.loc[:, [c for c in df.columns if not c.startswith("Unnamed")]]
        # A handful of files (TSLA) mix MM/DD/YYYY and YYYY-MM-DD formats in
        # the same CSV — pandas' "mixed" parser handles both.
        df["ts"] = pd.to_datetime(df["DateTime"], utc=True, format="mixed")

    df = df.rename(
        columns={"Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"}
    )
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    df = df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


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


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
