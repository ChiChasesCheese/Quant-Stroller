"""Fetch and cache real daily OHLC time series from public sources.

Reachable sources from this sandbox (verified 2026-06-24):

  - ``raw.githubusercontent.com``  (always reachable)
      * ``coinmetrics/data``         crypto reference rates (close only)
      * ``datasets/finance-vix``     CBOE VIX daily OHLC, 1990 → present
  - ``query1.finance.yahoo.com``   the Yahoo Finance v8 chart endpoint —
      reachable from this sandbox and the cleanest source for US equity
      ETF and index OHLC up to the present day. We use it for SPY/QQQ/IWM/
      DIA and the index symbols ^GSPC/^NDX/^RUT/^DJI. Documented in
      research/meta/ as the chosen DataSource for daily equity bars.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent
runs do not re-pull. Delete the parquet file to force a re-pull.
"""

from __future__ import annotations

import io
import json
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
YAHOO_CHART_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"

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
        df["ts"] = pd.to_datetime(df["date"], format="ISO8601", utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_yahoo(
    symbol: str,
    start: str = "2000-01-01",
    end: str = "2026-06-23",
) -> pd.DataFrame:
    """Fetch daily OHLCV from Yahoo Finance v8 chart endpoint.

    ``symbol`` is the Yahoo identifier (e.g. ``SPY``, ``QQQ``, ``^GSPC``).
    The cache key folds the symbol (with ``^`` and ``=`` replaced) plus the
    [start, end] window so cross-window calls re-use shared prefixes.
    """
    safe = symbol.replace("^", "idx_").replace("=", "_eq_").replace("/", "_")
    cache = CACHE_DIR / f"yahoo_{safe}_{start}_{end}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    p1 = int(pd.Timestamp(start, tz="UTC").timestamp())
    p2 = int(pd.Timestamp(end, tz="UTC").timestamp())
    url = f"{YAHOO_CHART_BASE}/{urllib.parse.quote(symbol)}?period1={p1}&period2={p2}&interval=1d"
    raw = _http_get(url)
    j = json.loads(raw.decode("utf-8"))
    result = j["chart"]["result"][0]
    ts = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(ts, unit="s", utc=True).normalize(),
            "open": quote["open"],
            "high": quote["high"],
            "low": quote["low"],
            "close": quote["close"],
            "volume": quote.get("volume", [0.0] * len(ts)),
        }
    )
    df = df.dropna(subset=["close"]).reset_index(drop=True)
    df["volume"] = df["volume"].fillna(0.0)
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
