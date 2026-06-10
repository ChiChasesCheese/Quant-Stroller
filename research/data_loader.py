"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
the allowlist are:

  - ``coinmetrics/data`` (MIT) for crypto reference rates. Synthesize OHLC = close.
  - ``datasets/finance-vix`` (PDDL) for the CBOE VIX daily OHLC.
  - ``willhjw/big_movers`` for SPY daily OHLC (2000-06-08 → 2026-03-20).
  - ``vijinho/sp500`` for ^GSPC (S&P 500 cash index) daily OHLC (1950 → late 2024).
  - ``ejtraderLabs/historical-data`` for major FX daily OHLC (2012-12 → 2020-01).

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
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
GSPC_URL = "https://raw.githubusercontent.com/vijinho/sp500/master/csv/sp500.csv"
FX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"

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
    """Daily CBOE VIX OHLC from datasets/finance-vix.

    The upstream header / date format has flipped between MM/DD/YYYY and
    YYYY-MM-DD across snapshots, so we let pandas infer.
    """
    cache = CACHE_DIR / "VIX.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(VIX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_spy() -> pd.DataFrame:
    """Daily SPY OHLCV from willhjw/big_movers.

    Source schema: ``DateTime,Open,High,Low,Close,Volume`` with dates in
    ``MM/DD/YYYY`` and rows sorted newest-first. We resort ascending and
    normalize to the project's bars convention. The 'Close' column is
    inferred to already be split-adjusted (matches Yahoo's split/div-adjusted
    series within rounding for a 2019 spot check).
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df = df.rename(
        columns={
            "DateTime": "ts",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    df["ts"] = pd.to_datetime(df["ts"], format="%m/%d/%Y", utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].astype(
        {"open": float, "high": float, "low": float, "close": float, "volume": float}
    )
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_gspc() -> pd.DataFrame:
    """Daily S&P 500 index OHLCV from vijinho/sp500.

    Source schema: ``id,"Date",Open,High,Low,Close,Adj Close,Volume``.
    We use the unadjusted ``Close`` here (the index itself is not subject
    to dividend reinvestment in the way an ETF is, but the file mirrors
    Yahoo's series which provides both columns; ``Close`` and ``Adj
    Close`` coincide for an index). Covers 1950 → late 2024.
    """
    cache = CACHE_DIR / "GSPC.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(GSPC_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip().strip('"') for c in df.columns]
    df = df.rename(
        columns={
            "Date": "ts",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].astype(
        {"open": float, "high": float, "low": float, "close": float, "volume": float}
    )
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX OHLC from ejtraderLabs/historical-data.

    Source schema: ``Date,open,high,low,close,tick_volume`` with prices
    scaled x100000 (MetaTrader-5 raw). We divide by 1e5 to get conventional
    quote-currency-per-1-base. Covers 2012-12 → 2020-01.

    Args:
        pair: e.g., "EURUSD", "USDJPY", "GBPUSD".
    """
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{FX_BASE}/{pair}/{pair}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df = df.rename(columns={"Date": "ts", "tick_volume": "volume"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float) / 1e5
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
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
