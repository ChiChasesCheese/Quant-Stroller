"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) — crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be).
  - ``datasets/finance-vix`` (PDDL licence) — CBOE VIX daily OHLC.
  - ``OStochastic/Daily-SPY-data-from-2000-2025`` — SPY full OHLCV 2000→2025.
  - ``davynoe/ms-pred`` — MSFT full OHLCV 1986→2025 (Yahoo dump).
  - ``Anthonyfam/1955-YTD-Data`` — GLD / RUT / DOW daily open+close, derived
    high/low set to max/min(open, close) since intraday is not published.
    Fine for close-to-close strategies (TSMOM, mean reversion); not fine
    for breakout / intrabar strategies — flagged at the use-site.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent
runs do not re-pull. To force a re-pull, delete the parquet file.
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
SPY_URL = (
    "https://raw.githubusercontent.com/OStochastic/Daily-SPY-data-from-2000-2025/main/spy_data.csv"
)
MSFT_URL = "https://raw.githubusercontent.com/davynoe/ms-pred/master/MSFT.csv"
ANTHONYFAM_BASE = (
    "https://raw.githubusercontent.com/Anthonyfam/1955-YTD-Data/main/"
    "{symbol}_open_close_1955to_today.csv"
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
    """SPY daily OHLCV via OStochastic dump (Yahoo source). 2000-01 → 2025-08."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    # File header is three rows: a column-label row, a ticker row, a blank "Date" row.
    df = pd.read_csv(
        io.BytesIO(raw),
        skiprows=3,
        header=None,
        names=["date", "close", "high", "low", "open", "volume"],
    )
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.dropna().sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_msft() -> pd.DataFrame:
    """MSFT daily OHLCV via davynoe/ms-pred (Yahoo dump). 1986-03 → 2025-02."""
    cache = CACHE_DIR / "MSFT.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(MSFT_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_anthonyfam(symbol: str) -> pd.DataFrame:
    """Open+close daily series for GLD / RUT / DOW / SPY / MAG7 from
    Anthonyfam/1955-YTD-Data. High/low are unavailable so we synthesize
    them as max/min(open, close) — that's fine for any close-to-close
    strategy but invalidates pure breakout / ATR strategies on these
    series (callers should flag this). Volume is 0."""
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = ANTHONYFAM_BASE.format(symbol=symbol)
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    df["open"] = df["open"].astype(float)
    df["close"] = df["close"].astype(float)
    # max/min of (open, close) is a conservative bracket: real high ≥ either,
    # real low ≤ either, but at daily granularity this proxy is sufficient
    # for the close-driven strategies we test against in this file.
    df["high"] = df[["open", "close"]].max(axis=1)
    df["low"] = df[["open", "close"]].min(axis=1)
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.dropna().sort_values("ts").reset_index(drop=True)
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
