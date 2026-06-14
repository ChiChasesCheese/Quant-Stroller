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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

# Mapping ``Symbol.code``-style two-letter / G10 names → the country label used
# inside ``datasets/exchange-rates``. The dataset publishes one rate per
# country per day, quoted as *foreign currency per USD* (e.g. JPY=159.23 →
# 1 USD = 159.23 JPY). We invert to USD-per-FCU below so the resulting
# "price" series rises when the foreign currency strengthens — the
# orientation a long-only ``Strategy`` actually wants.
FX_COUNTRY = {
    "EUR": "Euro",
    "JPY": "Japan",
    "GBP": "United Kingdom",
    "AUD": "Australia",
    "CAD": "Canada",
    "CHF": "Switzerland",
    "NZD": "New Zealand",
    "SEK": "Sweden",
    "NOK": "Norway",
    "DKK": "Denmark",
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
    """Daily CBOE VIX OHLC from datasets/finance-vix.

    Note: the upstream CSV's date format has flip-flopped between
    ``MM/DD/YYYY`` (old) and ISO ``YYYY-MM-DD`` (current). We let pandas
    infer it rather than hardcoding a strptime template, so the loader
    doesn't break the next time the upstream maintainer rebuilds the file.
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


_FX_CACHE_RAW = "FX_RAW"


def _load_fx_panel() -> pd.DataFrame:
    """Fetch (and cache) the entire exchange-rates daily.csv once per session."""
    cache = CACHE_DIR / f"{_FX_CACHE_RAW}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["Date"] = pd.to_datetime(df["Date"], utc=True)
    df = df.dropna(subset=["Exchange rate"])
    df = df.sort_values("Date").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(code: str) -> pd.DataFrame:
    """Daily FX bars for a G10 currency vs USD.

    The upstream CSV publishes the rate as *foreign units per USD*. We invert
    once here so the returned ``close`` is "USD value of one FCU", which means:

      - return > 0  →  FCU strengthened vs USD (long the FCU paid off);
      - a TSMOM long signal on the returned series reads as "go long FCU".

    OHLC degenerate to close, volume = 0 (the dataset has no intraday). For a
    daily close-to-close strategy this is sufficient — disclosed in the
    research note.
    """
    if code not in FX_COUNTRY:
        raise KeyError(f"Unknown FX code {code}; known: {sorted(FX_COUNTRY)}")
    country = FX_COUNTRY[code]
    cache = CACHE_DIR / f"FX_{code}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    panel = _load_fx_panel()
    sub = panel[panel["Country"] == country].copy()
    if sub.empty:
        raise RuntimeError(f"No rows for {country} in exchange-rates panel")
    sub["close"] = 1.0 / sub["Exchange rate"].astype(float)
    sub = sub.rename(columns={"Date": "ts"})
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = sub[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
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
