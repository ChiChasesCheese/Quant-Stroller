"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``. The free, redistributable, daily-resolution
sources that work from inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close.
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``FarhanAli97/*-Stock-Data-*`` (Yahoo Finance pass-through) for major
    individual US stocks. Discovered in 2026-05; previously the SPY/AAPL
    gap recorded in ``meta/2026-05-07-bottlenecks.md`` could not be filled.
    Each repo carries one ticker's daily OHLC from IPO through Dec 2024.
  - ``ejtraderLabs/historical-data`` (no licence asserted, public dataset)
    for major FX daily OHLC through 2022-03. The numeric scale is
    100,000x standard quote (e.g. EURUSD 1.10 stored as 110,000); we
    normalize at load time.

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

# FarhanAli97 hosts one stock per repo. Path convention is consistent so we
# keep one URL template per ticker discovered at validation time.
STOCK_REPOS: dict[str, str] = {
    "AAPL": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
        "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
    ),
    "MSFT": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024/main/"
        "Microsoft%20(MSFT)%20From%201986%20To%20Dec-2024.csv"
    ),
    "AMZN": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Amazon-AMZN-Stock-Data-1997-to-December-2024/main/"
        "Amazon%20(AMZN)%20From%201997%20To%20Dec-2024.csv"
    ),
    "NVDA": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "NVIDIA-NVDA-Stock-Data-1999-to-December-2024/main/"
        "NVIDIA%20(NVDA)%20From%201999%20To%20Dec-2024.csv"
    ),
    "INTC": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Intel-INTC-Stock-Data-1971-to-December-2024/main/"
        "Intel%20(INTC)%20From%201971%20To%20Dec-2024.csv"
    ),
}

# Forex daily OHLC; stored at 100000x. Coverage 2012-12 to 2022-03.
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
    """Fetch a single US stock daily OHLC from ``FarhanAli97/*`` (Yahoo Finance
    pass-through). Returns bars with the project standard ``ts`` column.

    Coverage notes (Dec 2024 cutoff per source):
        AAPL: 1980-12-12 →
        MSFT: 1986-03-13 →
        AMZN: 1997-05-15 →
        NVDA: 1999-01-22 →
        INTC: 1971-10-13 →
    """
    if ticker not in STOCK_REPOS:
        raise KeyError(f"No stock repo configured for {ticker!r}. Supported: {sorted(STOCK_REPOS)}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(STOCK_REPOS[ticker])
        df = pd.read_csv(io.BytesIO(raw))
        # Source header: Date,Open,High,Low,Close,Volume. Date carries a
        # timezone-aware "00:00:00-05:00" suffix from yfinance; pandas parses
        # cleanly and we normalize to UTC.
        df.columns = [c.strip().lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df.rename(columns={"open": "open", "high": "high", "low": "low", "close": "close"})
        if "volume" not in df.columns:
            df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].astype(
            {"open": float, "high": float, "low": float, "close": float, "volume": float}
        )
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(pair: str) -> pd.DataFrame:
    """Fetch a major FX daily OHLC from ``ejtraderLabs/historical-data``.

    Source uses a 100,000x integer scale (so EURUSD 1.10 is stored as
    110,000). We normalize at load time so the close column is in the
    standard quote.

    Coverage: 2012-12-04 → 2022-03-04. Pairs available: EURUSD, GBPUSD,
    USDJPY, AUDUSD, USDCAD, USDCHF, EURJPY, EURGBP, EURCHF, GBPJPY,
    AUDJPY, XAUUSD.
    """
    pair_upper = pair.upper()
    cache = CACHE_DIR / f"FX_{pair_upper}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        url = f"{FX_BASE}/{pair_upper}/{pair_upper}d1.csv"
        raw = _http_get(url)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip().lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        # Normalize from the integer 100,000x scale used by ejtraderLabs.
        # JPY-quoted pairs and gold are stored at a 1,000x scale because the
        # natural quote magnitude is ~100 not ~1, so 100,000x produces silly
        # numbers like 11,000,000.
        scale = 1_000.0 if (pair_upper.endswith("JPY") or pair_upper == "XAUUSD") else 100_000.0
        for col in ("open", "high", "low", "close"):
            df[col] = df[col].astype(float) / scale
        if "tick_volume" in df.columns:
            df["volume"] = df["tick_volume"].astype(float)
        else:
            df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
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
