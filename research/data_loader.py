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

# Traditional-market sources reachable from the raw.githubusercontent.com
# allowlist (found 2026-05-23, supersedes the "no equity data" finding in
# research/meta/2026-05-07-bottlenecks.md):
#   - plotly/datasets/all_stocks_5yr.csv: S&P 500 daily OHLCV, 2013-02 → 2018-02
#     (505 tickers, 1259 bars each). Real US equity prices.
#   - datasets/exchange-rates/daily.csv: Fed H.10 daily noon FX rates vs USD,
#     1971 → present (22 currencies). Real traditional FX.
EQUITY_URL = "https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv"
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


def _equity_raw() -> pd.DataFrame:
    """Whole S&P 500 5-year OHLCV table, cached locally as parquet."""
    cache = CACHE_DIR / "sp500_5yr.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(EQUITY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume", "Name"]].copy()
    df = df.rename(columns={"Name": "symbol"}).sort_values(["symbol", "ts"])
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_equity_panel(tickers: list[str]) -> pd.DataFrame:
    """Wide (ts x ticker) daily close panel for S&P 500 names, 2013-2018.

    Columns are the requested tickers (those present in the dataset); the
    index is a UTC DatetimeIndex of trading days. NaN where a ticker did not
    trade on a given day. This is the canonical input shape for
    ``PortfolioStrategy`` / ``PortfolioEngine``.
    """
    raw = _equity_raw()
    sub = raw[raw["symbol"].isin(tickers)]
    wide = sub.pivot(index="ts", columns="symbol", values="close").sort_index()
    present = [t for t in tickers if t in wide.columns]
    return wide[present]


def fetch_fx_panel(countries: list[str]) -> pd.DataFrame:
    """Wide (ts x country) daily FX rate panel vs USD, 1971-present.

    The dataset quotes one rate per (date, country); we pivot to a wide
    close panel. Index is a UTC DatetimeIndex; NaN before a series starts
    (e.g. the Euro begins 1999). Forward-fill of weekend/holiday gaps is
    left to the caller.
    """
    cache = CACHE_DIR / "fx_daily.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df = df.rename(columns={"Date": "ts", "Country": "country", "Exchange rate": "rate"})
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df["rate"] = pd.to_numeric(df["rate"], errors="coerce")
        df = df.dropna(subset=["rate"]).sort_values(["country", "ts"]).reset_index(drop=True)
        df.to_parquet(cache)
    sub = df[df["country"].isin(countries)]
    wide = sub.pivot(index="ts", columns="country", values="rate").sort_index()
    present = [c for c in countries if c in wide.columns]
    return wide[present]


def slice_panel(panel: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive date slice on a wide (ts-indexed) panel."""
    s = pd.Timestamp(start, tz="UTC")
    out = panel[panel.index >= s]
    if end is not None:
        out = out[out.index <= pd.Timestamp(end, tz="UTC")]
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
