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

# FRED H.10 daily exchange rates and EIA commodity prices, mirrored as CSV by
# datahub.io and updated through the current month. These are the only
# traditional-market daily-resolution series we have found inside the
# sandbox's ``raw.githubusercontent.com``-only allowlist (see
# ``research/meta/2026-05-07-bottlenecks.md``).
FX_DAILY_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
WTI_DAILY_URL = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv"
BRENT_DAILY_URL = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/brent-daily.csv"
NATGAS_DAILY_URL = "https://raw.githubusercontent.com/datasets/natural-gas/main/data/daily.csv"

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


def fetch_fx(country: str) -> pd.DataFrame:
    """Fetch a single currency from the FRED H.10 daily exchange rates CSV.

    The upstream CSV is long-format (``Date,Country,Exchange rate``). We
    cache the *full* dataset once and slice by country on subsequent calls.

    Quote convention: FRED reports as "Exchange rate" relative to USD; the
    units vary by series. For Japan, UK, Switzerland, Canada the units are
    JPY-per-USD / GBP-per-USD / CHF-per-USD / CAD-per-USD. For the Euro and
    Australia entries the unit is also foreign-per-USD (so the printed value
    for "Euro" looks like 0.85, the *inverse* of the conventional EUR/USD
    quote). This does not affect a momentum strategy — momentum signs and
    log-return scaling are unit-invariant.
    """
    full_cache = CACHE_DIR / "fx_fred_daily.parquet"
    if full_cache.exists():
        full = pd.read_parquet(full_cache)
    else:
        raw = _http_get(FX_DAILY_URL)
        full = pd.read_csv(io.BytesIO(raw))
        full.columns = [c.strip() for c in full.columns]
        # Rename for friendlier indexing.
        full = full.rename(columns={"Exchange rate": "rate"})
        full["Date"] = pd.to_datetime(full["Date"], utc=True)
        full = full.dropna(subset=["rate"])
        full.to_parquet(full_cache)

    sub = full[full["Country"] == country].copy()
    if sub.empty:
        raise ValueError(f"No FRED FX rows for country={country!r}")
    sub = sub.rename(columns={"Date": "ts", "rate": "close"})
    sub = sub.sort_values("ts").reset_index(drop=True)
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    return sub[["ts", "open", "high", "low", "close", "volume"]]


def fetch_commodity(name: str) -> pd.DataFrame:
    """Fetch a EIA daily commodity series: ``name`` in {"wti", "brent", "natgas"}."""
    urls = {
        "wti": WTI_DAILY_URL,
        "brent": BRENT_DAILY_URL,
        "natgas": NATGAS_DAILY_URL,
    }
    if name not in urls:
        raise ValueError(f"Unknown commodity {name!r}; supported: {list(urls)}")

    cache = CACHE_DIR / f"{name}_daily.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    raw = _http_get(urls[name])
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df = df.rename(columns={"Date": "ts", "Price": "close"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]]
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
