"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``FarhanAli97/<TICKER>-Stock-Data-<from>-to-December-2024`` for a
    selection of large-cap US equity daily OHLC. The current FarhanAli97
    universe known to work: AAPL, MSFT, INTC, NVDA, AMZN, ADBE. Data ranges
    from each ticker's IPO through 2024-11-29.

These files cover at least 2018→2024-11, which is the 5-year horizon the
task requires (including the 2020 COVID crash, 2021 bull, 2022 rate-hike
bear, 2023-2024 recovery — the four canonical regime archetypes).

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.
"""

from __future__ import annotations

import io
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"

# FarhanAli97 publishes one repository per ticker; the CSV filename is a
# verbose human-readable string. We map ticker -> (repo slug, filename).
FARHAN_STOCKS: dict[str, tuple[str, str]] = {
    "AAPL": (
        "Apple-AAPL-Stock-Data-1980-to-December-2024",
        "Apple (AAPL) From 1980 To Dec-2024.csv",
    ),
    "MSFT": (
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024",
        "Microsoft (MSFT) From 1986 To Dec-2024.csv",
    ),
    "INTC": (
        "Intel-INTC-Stock-Data-1971-to-December-2024",
        "Intel (INTC) From 1971 To Dec-2024.csv",
    ),
    "NVDA": (
        "NVIDIA-NVDA-Stock-Data-1999-to-December-2024",
        "NVIDIA (NVDA) From 1999 To Dec-2024.csv",
    ),
    "AMZN": (
        "Amazon-AMZN-Stock-Data-1997-to-December-2024",
        "Amazon (AMZN) From 1997 To Dec-2024.csv",
    ),
    "ADBE": (
        "Adobe-ADBE-Stock-Data-1986-to-December-2024",
        "Adobe (ADBE) From 1986 To Dec-2024.csv",
    ),
}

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


def fetch_stock(ticker: str) -> pd.DataFrame:
    """Fetch a US-equity daily OHLC bar frame from the FarhanAli97 mirrors.

    Columns: ts (UTC midnight), open, high, low, close, volume.
    Volume is left as float for consistency with the other loaders.
    """
    if ticker not in FARHAN_STOCKS:
        raise KeyError(f"FARHAN_STOCKS lacks {ticker!r}; known tickers: {sorted(FARHAN_STOCKS)}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    repo, fname = FARHAN_STOCKS[ticker]
    quoted = urllib.parse.quote(fname)
    url = f"https://raw.githubusercontent.com/FarhanAli97/{repo}/main/{quoted}"
    raw = _http_get(url, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip().lower() for c in df.columns]
    # FarhanAli97 dates carry an explicit tz offset (e.g. -05:00). pandas
    # parses them as tz-aware automatically; convert to UTC, drop the time
    # to keep daily semantics aligned with the other sources.
    df["ts"] = pd.to_datetime(df["date"], utc=True).dt.normalize()
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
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
