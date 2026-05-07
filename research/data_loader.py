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
FRED_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

UA = {"User-Agent": "Mozilla/5.0"}

# FRED H.10 reports currency *per* USD. To get the more conventional
# "USD per foreign" (= price of holding the foreign currency), we invert.
# These are the country labels that exist in the redistributed CSV.
FX_COUNTRY = {
    "AUD": "Australia",
    "NZD": "New Zealand",
    "NOK": "Norway",
    "SEK": "Sweden",
    "CAD": "Canada",
    "JPY": "Japan",
    "GBP": "United Kingdom",
    "CHF": "Switzerland",
    "EUR": "Euro",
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


def fetch_fx(symbol: str) -> pd.DataFrame:
    """Fetch FRED H.10 daily exchange-rate series for one currency.

    Returns OHLC bars (daily, UTC), close = 1 / (currency-per-USD), so a
    rising series means the foreign currency is *appreciating* against
    the USD. This convention makes "long ``symbol``" = profit when the
    foreign currency strengthens, which is the natural framing for a
    long-only allocation engine.

    Args:
        symbol: 3-letter ISO code present in ``FX_COUNTRY`` (e.g. "AUD").
    """
    if symbol not in FX_COUNTRY:
        raise ValueError(f"unknown FX symbol {symbol!r}; supported: {list(FX_COUNTRY)}")
    cache = CACHE_DIR / f"FX_{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    raw = _http_get(FRED_FX_URL)
    full = pd.read_csv(io.BytesIO(raw))
    sub = full[full["Country"] == FX_COUNTRY[symbol]].copy()
    if sub.empty:
        raise RuntimeError(f"no FRED rows for {symbol}")
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
    rate = pd.to_numeric(sub["Exchange rate"], errors="coerce")
    # Skip rows where the published rate is NaN (FRED occasionally
    # leaves holiday rows blank). Avoid forward-filling: that would
    # synthesize trading bars on closed-market days.
    sub = sub[rate.notna()].copy()
    sub["rate"] = rate[rate.notna()].to_numpy()
    # Invert to USD-per-foreign so "long" means buying the foreign.
    sub["close"] = 1.0 / sub["rate"]
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = sub[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    out = out.reset_index(drop=True)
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
