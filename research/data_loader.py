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

# Equity OHLC, 2015-01-02 → 2026-03-31 in standard Yahoo schema
# (Date, Open, High, Low, Close, Adj Close, Volume), survey'd in the
# 2026-06-17 agent run; URLs return HTTP 200 inside the sandbox allowlist.
LEVTITANYAN_BASE = (
    "https://raw.githubusercontent.com/levtitanyan/"
    "intelligent-portfolio-management-system/main/data/tech30/raw"
)
LEVTITANYAN_TICKERS = (
    "SPY",
    "QQQ",
    "DIA",
    "IWM",
    "AAPL",
    "MSFT",
    "GOOGL",
    "AMZN",
    "NVDA",
    "JPM",
    "BAC",
    "XOM",
    "CVX",
    "KO",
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


def fetch_equity(ticker: str) -> pd.DataFrame:
    """Fetch daily OHLC for a US equity / ETF ticker.

    Uses Adjusted Close as ``close`` so dividends and splits are baked in —
    required for any total-return backtest. Open/High/Low are pre-adjustment
    in this dataset, so we scale them by the adj-factor to keep relative
    bar shapes consistent (rarely matters for daily close-to-close strategies,
    but avoids surprises if a future strategy inspects bar geometry).
    """
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    if ticker not in LEVTITANYAN_TICKERS:
        raise ValueError(f"ticker {ticker!r} not in known equity list {LEVTITANYAN_TICKERS}")
    url = f"{LEVTITANYAN_BASE}/{ticker}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    # Yahoo schema. Use Adj Close as ``close`` so total-return economics hold.
    adj_factor = df["Adj Close"] / df["Close"]
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(df["Date"], utc=True),
            "open": df["Open"] * adj_factor,
            "high": df["High"] * adj_factor,
            "low": df["Low"] * adj_factor,
            "close": df["Adj Close"],
            "volume": df["Volume"].astype(float),
        }
    )
    out = out.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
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
