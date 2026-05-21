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

UA = {"User-Agent": "Mozilla/5.0"}

# Mapping from Fed H.10 dataset country name to (display ticker, quote_convention).
# Quote convention "foreign_per_usd" means the dataset value is foreign-currency per
# 1 USD (e.g. JPY 158.69, AUD 1.40). Quote convention "usd_per_foreign" means the
# dataset value is USD per 1 foreign-currency (e.g. EUR/USD style). The Fed H.10
# panel is uniformly "foreign_per_usd" for all currencies, so an USD-per-foreign
# (i.e. "value of foreign currency in USD") panel is obtained by inverting every
# series. The XSReversal strategy is sign-symmetric in this transform (it only
# uses cross-sectional z-scores of log-returns), but we prefer the USD-per-foreign
# convention so positive returns mean the foreign currency appreciated.
G10_FX = {
    "Euro": "EUR",
    "United Kingdom": "GBP",
    "Japan": "JPY",
    "Switzerland": "CHF",
    "Australia": "AUD",
    "Canada": "CAD",
    "New Zealand": "NZD",
    "Sweden": "SEK",
    "Norway": "NOK",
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


def fetch_fx_panel(countries: list[str] | None = None) -> pd.DataFrame:
    """Wide (date x currency) close panel of USD-per-foreign exchange rates.

    Source: `datasets/exchange-rates` (Fed H.10), daily, 1971-present. The
    raw values are foreign-per-USD; we invert to USD-per-foreign so that a
    rising series means the foreign currency appreciated against USD. This
    convention is the right one for "long the currency" interpretation.

    Args:
        countries: subset of country names (Fed dataset labels). Defaults to
            the full G10 set defined in ``G10_FX``.

    Returns:
        DataFrame indexed by a tz-aware UTC datetime, with columns named by
        the 3-letter ticker (EUR, GBP, JPY, ...). NaN where the FX market
        was closed (weekends/holidays). Forward-fills are NOT applied here
        -- consumers can decide.
    """
    cache = CACHE_DIR / "FX_G10.parquet"
    if cache.exists():
        wide = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        df = df[df["Country"].isin(G10_FX)].copy()
        df["ticker"] = df["Country"].map(G10_FX)
        df["Date"] = pd.to_datetime(df["Date"], utc=True)
        # Pivot to wide: rows = date, cols = ticker, values = rate.
        wide = df.pivot(index="Date", columns="ticker", values="Exchange rate")
        # Convert foreign_per_usd -> usd_per_foreign.
        wide = 1.0 / wide
        wide = wide.sort_index()
        wide.to_parquet(cache)
    if countries is not None:
        cols = [G10_FX[c] for c in countries if c in G10_FX]
        wide = wide[cols]
    return wide


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
