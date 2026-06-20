"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) for FRED H.10 daily foreign-
    exchange rates. The CSV has one row per (date, country) and reports
    *foreign currency per USD* for most countries; the dataset documents
    that EUR, GBP, AUD, and NZD are reported in the inverse direction
    (USD per foreign). Our ``fetch_fx`` helper normalises everything to a
    consistent USD-base orientation so the resulting series can be fed
    into a single-asset Strategy without per-pair sign-bookkeeping.

These files cover at least 1999→present for the major FX pairs and
2010→present for the principal crypto majors, which is well beyond the
5-year horizon the task requires. SPY / AAPL daily OHLC could not be
fetched within the sandbox; this constraint is recorded under
research/meta/.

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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# Country labels as they appear in the FRED H.10 CSV. We expose canonical
# FX pair names (``EURUSD`` etc.) on top of these.
_FX_COUNTRY = {
    "EURUSD": "Euro",
    "GBPUSD": "United Kingdom",
    "AUDUSD": "Australia",
    "NZDUSD": "New Zealand",
    "USDJPY": "Japan",
    "USDCHF": "Switzerland",
    "USDCAD": "Canada",
    "USDSEK": "Sweden",
    "USDNOK": "Norway",
}

# The FRED H.10 dataset reports most countries as "foreign currency per
# USD" (so a *higher* value means USD strengthens). EUR, GBP, AUD and NZD
# are by convention reported as "USD per foreign" (so a *higher* value
# means the foreign currency strengthens). To keep all our series in a
# consistent "price of pair" orientation — where the *base* currency
# rising is positive — we invert the FRED quote for the inverted-quote
# group. After this normalisation, ``EURUSD`` rising = EUR strengthening
# vs USD, ``USDJPY`` rising = USD strengthening vs JPY. This matches
# standard FX quoting on every retail platform.
_FX_INVERT_FRED = {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"}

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


_fx_panel_cache: dict[str, pd.DataFrame] = {}


def _fetch_fx_panel() -> pd.DataFrame:
    """Memoised single load of the long-format FRED H.10 daily CSV."""
    if "panel" in _fx_panel_cache:
        return _fx_panel_cache["panel"]
    cache = CACHE_DIR / "fx_h10_daily.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        df = df.rename(columns={"Exchange rate": "rate"})
        df["Date"] = pd.to_datetime(df["Date"], utc=True)
        df.to_parquet(cache)
    _fx_panel_cache["panel"] = df
    return df


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX OHLC for a major pair.

    Returns a frame with the standard ``[ts, open, high, low, close, volume]``
    columns, daily resolution, UTC index. As the underlying FRED CSV only
    publishes a single fixing per day, OHLC are all set to that fixing —
    daily-close-to-daily-close strategies do not depend on intra-bar
    structure, which is documented in the strategy and research notes.

    Pair codes follow standard FX convention:

      - ``EURUSD``, ``GBPUSD``, ``AUDUSD``, ``NZDUSD`` (USD-quote)
      - ``USDJPY``, ``USDCHF``, ``USDCAD``, ``USDSEK``, ``USDNOK`` (USD-base)

    Raises:
        KeyError: if the pair is not in the supported list.
    """
    if pair not in _FX_COUNTRY:
        raise KeyError(f"Unsupported FX pair {pair!r}. Supported: {sorted(_FX_COUNTRY)}")
    cache = CACHE_DIR / f"FX_{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    panel = _fetch_fx_panel()
    country = _FX_COUNTRY[pair]
    sub = panel[panel["Country"] == country].copy()
    if sub.empty:
        raise RuntimeError(f"No FRED rows for country {country!r} (pair={pair})")
    sub = sub.rename(columns={"Date": "ts", "rate": "close"})
    sub = sub[["ts", "close"]].dropna()
    # FRED H.10 publishes every series as "foreign currency per USD",
    # regardless of conventional quoting direction (so the EUR row in
    # the CSV is e.g. 0.86 = "EUR per USD", not the standard 1.16 =
    # "USD per EUR"). For pairs where the standard quote inverts the
    # FRED orientation (the four USD-quote pairs EUR/GBP/AUD/NZD), we
    # invert the close so a rising value of ``EURUSD`` corresponds to
    # the EUR strengthening, matching every retail FX platform.
    if pair in _FX_INVERT_FRED:
        sub["close"] = 1.0 / sub["close"]
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    sub = sub[["ts", "open", "high", "low", "close", "volume"]]
    sub = sub.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
    sub.to_parquet(cache)
    return sub


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
