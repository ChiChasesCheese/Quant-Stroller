"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be -- disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``willhjw/big_movers`` for SPY daily OHLC + volume covering
    2000-06 to 2025-09 (Yahoo-Finance-style daily export).
  - ``FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024`` for AAPL
    daily OHLC 1980-12 to 2024-11.
  - ``ejtraderLabs/historical-data`` for EUR/USD and USD/JPY daily bars
    2012-12 to 2022-03 (prices scaled x1e5 to be MT4-style; we descale).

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
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
AAPL_URL = (
    "https://raw.githubusercontent.com/FarhanAli97/"
    "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
    + urllib.parse.quote("Apple (AAPL) From 1980 To Dec-2024.csv")
)
FOREX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"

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
    """Daily SPY OHLC from willhjw/big_movers. Range: 2000-06 to 2025-09."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    # Columns: DateTime,Open,High,Low,Close,Volume — date in MM/DD/YYYY,
    # ordered newest-first.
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
        {
            "open": "float64",
            "high": "float64",
            "low": "float64",
            "close": "float64",
            "volume": "float64",
        }
    )
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_aapl() -> pd.DataFrame:
    """Daily AAPL OHLC from FarhanAli97. Range: 1980-12 to 2024-11."""
    cache = CACHE_DIR / "AAPL.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(AAPL_URL)
    df = pd.read_csv(io.BytesIO(raw))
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
    # Source timestamps look like '1980-12-12 00:00:00-05:00' -- parse with
    # tz then convert to UTC.
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].astype(
        {
            "open": "float64",
            "high": "float64",
            "low": "float64",
            "close": "float64",
            "volume": "float64",
        }
    )
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_forex(pair: str) -> pd.DataFrame:
    """Daily forex OHLC from ejtraderLabs. Pair like 'EURUSD' or 'USDJPY'.

    The source stores MT4-style integers: 5-decimal pairs (EUR/USD, GBP/USD)
    are scaled x1e5; 3-decimal JPY-quoted pairs (USD/JPY) are scaled x1e3.
    We detect this from the pair string and rescale to the natural quote.
    """
    sym = pair.upper()
    cache = CACHE_DIR / f"{sym}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{FOREX_BASE}/{sym}/{sym}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df = df.rename(columns={"Date": "ts", "tick_volume": "volume"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    scale = 1e3 if "JPY" in sym else 1e5
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float) / scale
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
