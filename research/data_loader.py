"""Fetch and cache real daily time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
Free, redistributable, daily-resolution sources that work from inside the
allowlist:

  - ``coinmetrics/data`` (MIT licence) — crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close. Daily close-to-close
    strategies are insensitive to intraday OHLC structure.
  - ``datasets/finance-vix`` (PDDL licence) — CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) — Federal Reserve H.10
    daily *close* foreign exchange reference rates (1971-present) for
    EUR, JPY, GBP, CAD, AUD, CHF, etc. Close only, OHLC synthesized.
  - ``datasets/oil-prices`` (PDDL licence) — WTI and Brent daily spot
    prices (1986/1987 onward). Close only, OHLC synthesized.

The FX series are real "traditional market" instruments traded daily on
major banks; oil benchmarks back the USO / BNO ETFs and CL/BZ futures.
Together they give us a robust traditional-market validation pool that
does *not* rely on the multi-decade crypto bull market.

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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"
WTI_URL = "https://raw.githubusercontent.com/datasets/oil-prices/master/data/wti-daily.csv"
BRENT_URL = "https://raw.githubusercontent.com/datasets/oil-prices/master/data/brent-daily.csv"

UA = {"User-Agent": "Mozilla/5.0"}

# ``datasets/exchange-rates`` uses a single "foreign currency units per 1
# USD" convention for *every* country, regardless of the Reuters / Bloomberg
# market quote. We expose each series under its source convention — the
# pairs-trading layer only cares about co-movement, so the quote direction
# is immaterial as long as we are consistent.
#
# Mapping is { internal_label -> source country name }.
FX_COUNTRIES: dict[str, str] = {
    "EUR": "Euro",
    "GBP": "United Kingdom",
    "AUD": "Australia",
    "JPY": "Japan",
    "CHF": "Switzerland",
    "CAD": "Canada",
}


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


def _close_only_to_bars(ts: pd.Series, close: pd.Series) -> pd.DataFrame:
    """Wrap a (ts, close) pair as the project's canonical bars df."""
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(ts, utc=True),
            "open": close.astype(float),
            "high": close.astype(float),
            "low": close.astype(float),
            "close": close.astype(float),
            "volume": 0.0,
        }
    )
    return df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)


def fetch_fx(currency: str) -> pd.DataFrame:
    """Daily ``<currency>``-per-USD close as bars (source convention preserved).

    ``currency`` ∈ keys of ``FX_COUNTRIES`` — e.g., ``"EUR"`` returns EUR
    per 1 USD daily back to the source's earliest record.
    """
    if currency not in FX_COUNTRIES:
        raise KeyError(f"unknown FX label {currency!r}; supported: {sorted(FX_COUNTRIES)}")
    cache = CACHE_DIR / f"FX_{currency}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    full = pd.read_csv(io.BytesIO(raw))
    country = FX_COUNTRIES[currency]
    sub = full[full["Country"] == country].copy()
    if sub.empty:
        raise RuntimeError(f"no rows for country {country!r} in FX CSV")
    sub["close"] = pd.to_numeric(sub["Exchange rate"], errors="coerce")
    df = _close_only_to_bars(sub["Date"], sub["close"])
    df.to_parquet(cache)
    return df


def fetch_oil(grade: str) -> pd.DataFrame:
    """Daily WTI or Brent crude oil close as bars. ``grade`` ∈ {'WTI','BRENT'}."""
    grade_u = grade.upper()
    if grade_u == "WTI":
        url, cache_name = WTI_URL, "OIL_WTI.parquet"
    elif grade_u == "BRENT":
        url, cache_name = BRENT_URL, "OIL_BRENT.parquet"
    else:
        raise KeyError(f"grade must be 'WTI' or 'BRENT', got {grade!r}")
    cache = CACHE_DIR / cache_name
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df["close"] = pd.to_numeric(df["Price"], errors="coerce")
    out = _close_only_to_bars(df["Date"], df["close"])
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
