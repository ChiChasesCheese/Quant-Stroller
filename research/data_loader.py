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

# 2026-06: SPY 25-year daily OHLC is available from willhjw/big_movers; a
# 5-year AAPL OHLC slice comes from observablehq/sample-datasets; and an
# 88-ticker 5-year cross-section is mirrored at yumoxu/stocknet-dataset.
# All three sit on raw.githubusercontent.com so the sandbox can reach them.
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
OBSERVABLE_BASE = "https://raw.githubusercontent.com/observablehq/sample-datasets/main"
STOCKNET_BASE = "https://raw.githubusercontent.com/yumoxu/stocknet-dataset/master/price/raw"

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
        # Upstream switched the date format from "%m/%d/%Y" to ISO. Use
        # ``format="mixed"`` so both work.
        df["ts"] = pd.to_datetime(df["date"], format="mixed", utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_spy() -> pd.DataFrame:
    """SPY daily OHLCV from willhjw/big_movers (covers ~2000-06 to 2025-09).

    The source CSV column order is DateTime,Open,High,Low,Close,Volume and
    dates are MM/DD/YYYY. We coerce to the canonical
    ``[ts, open, high, low, close, volume]`` schema with UTC-aware ts.
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPY_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["datetime"], format="%m/%d/%Y", utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df["volume"] = df["volume"].astype(float)
        df = df.sort_values("ts").drop_duplicates(subset=["ts"]).reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_observable_aapl() -> pd.DataFrame:
    """AAPL daily OHLCV from observablehq/sample-datasets (covers 2013-05 to 2018-05).

    Source columns: Date, Open, High, Low, Close, Adj Close, Volume.
    """
    cache = CACHE_DIR / "AAPL_obs.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(f"{OBSERVABLE_BASE}/aapl.csv")
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df["volume"] = df["volume"].astype(float)
        df = df.sort_values("ts").drop_duplicates(subset=["ts"]).reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_stocknet(ticker: str) -> pd.DataFrame:
    """Single-ticker daily OHLCV from yumoxu/stocknet-dataset (2012-09 → 2017-09).

    Source schema: ``Date,Open,High,Low,Close,Adj Close,Volume``. The ``Close``
    column is the unadjusted close; we keep that as ``close`` (and the
    ``adj close`` is dropped — the strategy works on price-as-traded).
    """
    safe = ticker.upper().replace("/", "_")
    cache = CACHE_DIR / f"stocknet_{safe}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(f"{STOCKNET_BASE}/{safe}.csv")
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df["volume"] = df["volume"].astype(float)
        df = df.sort_values("ts").drop_duplicates(subset=["ts"]).reset_index(drop=True)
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
