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
PY4FI_URL = (
    "https://raw.githubusercontent.com/yhilpisch/py4fi2nd/master/source/tr_eikon_eod_data.csv"
)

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


def fetch_fx_panel(countries: list[str]) -> pd.DataFrame:
    """Daily FX rates per USD for a list of countries from datasets/exchange-rates.

    Returns a wide panel (ts by country) of float rates expressed as
    ``foreign_currency_per_USD`` exactly as the Fed H.10 source provides
    them. To get USD/EUR convention etc, the caller can invert.

    The CSV is ~7 MB; we cache once under ``research/data/fx_daily.parquet``.
    """
    cache = CACHE_DIR / "fx_daily.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        df["Date"] = pd.to_datetime(df["Date"], utc=True)
        df.to_parquet(cache)

    missing = [c for c in countries if c not in df["Country"].unique()]
    if missing:
        raise ValueError(f"Unknown FX countries: {missing}")

    wide = df[df["Country"].isin(countries)].pivot_table(
        index="Date", columns="Country", values="Exchange rate", aggfunc="first"
    )
    # Some series have stretches of NaN on bank holidays etc — ffill within
    # each column up to a small gap; do not back-fill.
    wide = wide.sort_index().ffill(limit=5)
    wide.index.name = "ts"
    # Drop any leading rows where some currencies are not yet observed.
    wide = wide.dropna(how="any")
    return wide


def fetch_py4fi_panel(symbols: list[str]) -> pd.DataFrame:
    """Daily close panel for US equities/ETFs/FX/gold from the py4fi2nd CSV.

    Available column names in the source file:
      AAPL.O, MSFT.O, INTC.O, AMZN.O, GS.N, SPY, .SPX, .VIX, EUR=, XAU=, GDX, GLD

    The series cover 2010-01-04 → 2018-06-29. The caller is responsible
    for documenting that the sample ends before 2020 — this dataset is
    a sandbox-compatible substitute for live yfinance access; it does
    not cover the 2020-2025 regime.
    """
    cache = CACHE_DIR / "py4fi_eod.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(PY4FI_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df["Date"] = pd.to_datetime(df["Date"], utc=True)
        df = df.set_index("Date").sort_index()
        df.index.name = "ts"
        df.to_parquet(cache)

    missing = [s for s in symbols if s not in df.columns]
    if missing:
        raise ValueError(f"Unknown py4fi symbols: {missing}. Available: {list(df.columns)}")
    out = df[symbols].copy()
    out = out.ffill(limit=5)
    out = out.dropna(how="any")
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC.

    Works on both the OHLC (ts-as-column) shape and on wide panels (ts as
    index).
    """
    s = pd.Timestamp(start, tz="UTC")
    if "ts" in df.columns:
        out = df[df["ts"] >= s]
        if end is not None:
            out = out[out["ts"] <= pd.Timestamp(end, tz="UTC")]
        return out.reset_index(drop=True)
    out = df[df.index >= s]
    if end is not None:
        out = out[out.index <= pd.Timestamp(end, tz="UTC")]
    return out
