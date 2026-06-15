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

# Traditional-market daily price series. All are close-only (no full OHLC).
# These hosts are inside the sandbox's egress allowlist (raw.githubusercontent.com).
WTI_URL = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv"
BRENT_URL = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/brent-daily.csv"
NATGAS_URL = "https://raw.githubusercontent.com/datasets/natural-gas/main/data/daily.csv"
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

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


def _fetch_simple_close_csv(url: str, cache_name: str) -> pd.DataFrame:
    """Generic loader for two-column ``Date,Price`` CSVs (oil-prices, natgas).

    Synthesises OHLC = close (close-only series). Strategies that need
    true intraday OHLC must use a different source — pairs trading on
    daily close-to-close is the standard convention for this kind of
    spread arb and is what the academic literature works on.
    """
    cache = CACHE_DIR / f"{cache_name}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(url)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        if "price" not in df.columns or "date" not in df.columns:
            raise RuntimeError(f"Expected Date,Price columns, got {list(df.columns)}")
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df["close"] = df["price"].astype(float)
        df = df.dropna(subset=["close"])
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_wti() -> pd.DataFrame:
    """Daily Cushing WTI spot price (EIA), redistributed by datasets/oil-prices."""
    return _fetch_simple_close_csv(WTI_URL, "WTI")


def fetch_brent() -> pd.DataFrame:
    """Daily Europe Brent spot price (EIA), redistributed by datasets/oil-prices."""
    return _fetch_simple_close_csv(BRENT_URL, "BRENT")


def fetch_natgas() -> pd.DataFrame:
    """Daily Henry Hub natural gas price (EIA), redistributed by datasets/natural-gas."""
    return _fetch_simple_close_csv(NATGAS_URL, "NATGAS")


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily exchange rate for one country (vs USD) from the Federal Reserve H.10
    release, redistributed by datasets/exchange-rates.

    The CSV holds 22 countries stacked; this picks one and returns the
    standard OHLC-shape frame. Series go back to 1971 for most majors
    (Australia, Canada, Japan, Switzerland, United Kingdom), and to 1999
    for the Euro. Values are quoted per-USD where applicable; we treat the
    quote as the close and let strategies handle the convention.

    Args:
        country: one of the country strings in the source ("Australia",
            "Canada", "Euro", "Japan", "Switzerland", "United Kingdom", ...).
    """
    safe = country.replace(" ", "_")
    cache = CACHE_DIR / f"FX_{safe}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    # Pull the whole stacked file once; cache each country slice separately.
    raw = _http_get(FX_URL)
    all_df = pd.read_csv(io.BytesIO(raw))
    if country not in set(all_df["Country"].unique()):
        raise ValueError(
            f"country {country!r} not present in FX dataset; "
            f"available: {sorted(all_df['Country'].unique())}"
        )
    df = all_df[all_df["Country"] == country].copy()
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df["close"] = df["Exchange rate"].astype(float)
    df = df.dropna(subset=["close"])
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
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
