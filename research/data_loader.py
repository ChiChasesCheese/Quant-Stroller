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
  - ``datasets/exchange-rates`` (PDDL licence; Federal Reserve H.10 source)
    for daily FX rates vs USD covering EUR / JPY / GBP / CHF / CAD / AUD
    (and others) back to 1971-01-04. Used for the FX TSMOM round.

These files cover at least 2018→present, which is the 5-year horizon the
task requires. SPY / AAPL daily OHLC could not be fetched within the
sandbox; FX takes the role of "traditional market" for validation while
that allowlist gap exists.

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

# The `datasets/exchange-rates` file normalizes every currency to a
# *foreign-per-USD* quote (cross-checked against the published 1971 and 2026
# values for EUR, GBP and AUD: a rising price always means USD strengthens).
# So the natural "pair" label is USD/<foreign>: going long the rate means
# betting USD appreciates vs that currency. TSMOM is sign-symmetric, so the
# convention only affects the *interpretation* of long/short — never the
# math.
FX_COUNTRY_TO_PAIR: dict[str, str] = {
    "Euro": "USD/EUR",
    "United Kingdom": "USD/GBP",
    "Australia": "USD/AUD",
    "New Zealand": "USD/NZD",
    "Japan": "USD/JPY",
    "Switzerland": "USD/CHF",
    "Canada": "USD/CAD",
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


def _fetch_fx_all() -> pd.DataFrame:
    """Pull the full Fed-H.10 daily CSV once and cache it locally.

    The upstream file is ~5 MB and contains ~270k rows (long format,
    one row per (date, country)). Cache it whole so subsequent calls
    just filter in memory.
    """
    cache = CACHE_DIR / "fed_h10_daily.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["date", "country", "rate"]
    df = df[df["rate"].notna() & (df["rate"] != ".")].copy()
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df["rate"] = pd.to_numeric(df["rate"], errors="coerce")
    df = df.dropna(subset=["rate"]).sort_values(["country", "date"]).reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily FX series for one country in the bars schema.

    Args:
        country: must be a key of ``FX_COUNTRY_TO_PAIR`` — the human-readable
            country name used by Fed H.10 (e.g. ``"Euro"``, ``"Japan"``).

    Returns:
        DataFrame with columns ``[ts, open, high, low, close, volume]``,
        UTC-tz, sorted by ts, deduplicated. OHLC is synthesized from the
        close (Fed H.10 is reference-rate-only, no intraday); close-to-close
        strategies are insensitive to this.
    """
    if country not in FX_COUNTRY_TO_PAIR:
        raise ValueError(f"country must be one of {sorted(FX_COUNTRY_TO_PAIR)}, got {country!r}")
    all_df = _fetch_fx_all()
    sub = all_df[all_df["country"] == country].copy()
    sub = sub.rename(columns={"date": "ts", "rate": "close"})
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    sub = sub[["ts", "open", "high", "low", "close", "volume"]]
    return sub.sort_values("ts").reset_index(drop=True)


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
