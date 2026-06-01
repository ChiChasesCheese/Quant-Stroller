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
# FRED H.10 daily noon-fix rates (Federal Reserve), redistributed under PDDL.
# Each row is (Date, Country, Exchange rate). Convention is foreign-currency-
# per-USD for most countries, but for the historically inverted majors
# (Australia, Euro, United Kingdom, New Zealand, Ireland) it is USD per local.
# For the spread / cointegration logic the convention does not matter — only
# log-price *changes* feed into the hedge ratio and z-score.
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
OIL_WTI_URL = "https://raw.githubusercontent.com/datasets/oil-prices/master/data/wti-daily.csv"
OIL_BRENT_URL = "https://raw.githubusercontent.com/datasets/oil-prices/master/data/brent-daily.csv"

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
    """Daily FRED H.10 forex rate for ``country`` (e.g. ``"Australia"``,
    ``"Euro"``, ``"United Kingdom"``, ``"Switzerland"``, ``"Japan"``,
    ``"Canada"``, ``"New Zealand"``).

    Returns OHLC bars in the standard repo layout. Daily resolution; no
    intraday detail is available from the H.10 release, so OHLC=close.
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        full = pd.read_csv(io.BytesIO(raw))
        sub = full[full["Country"] == country].copy()
        if sub.empty:
            raise RuntimeError(
                f"country {country!r} not found in H.10 dataset; available: "
                f"{sorted(full['Country'].unique())}"
            )
        sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
        sub = sub.dropna(subset=["Exchange rate"])
        sub = sub.rename(columns={"Exchange rate": "close"})
        sub["open"] = sub["close"]
        sub["high"] = sub["close"]
        sub["low"] = sub["close"]
        sub["volume"] = 0.0
        df = (
            sub[["ts", "open", "high", "low", "close", "volume"]]
            .sort_values("ts")
            .reset_index(drop=True)
        )
        df.to_parquet(cache)
    return df


def fetch_oil(kind: str = "wti") -> pd.DataFrame:
    """Daily WTI or Brent crude oil close. Returns OHLC bars (OHLC=close)."""
    if kind not in ("wti", "brent"):
        raise ValueError(f"kind must be 'wti' or 'brent', got {kind!r}")
    cache = CACHE_DIR / f"OIL_{kind.upper()}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        url = OIL_WTI_URL if kind == "wti" else OIL_BRENT_URL
        raw = _http_get(url)
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df = df.rename(columns={"Price": "close"})
        df = df.dropna(subset=["close"])
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = (
            df[["ts", "open", "high", "low", "close", "volume"]]
            .sort_values("ts")
            .reset_index(drop=True)
        )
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
