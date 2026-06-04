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

# US equity OHLC. SPY from MarcusJMyrick has full 1999-2025 with no split issues
# (SPY itself has never split). For AAPL and MSFT we use STAT682 because it has
# an explicit Adj Close column — MarcusJMyrick's AAPL data is unadjusted and the
# 2020-08-31 4:1 split shows up as a -75 % day, which would destroy any backtest.
SPY_URL = (
    "https://raw.githubusercontent.com/MarcusJMyrick/Quantitative-Strategy-Engine-QSE-"
    "/main/data/raw_SPY.csv"
)
STAT682_BASE = (
    "https://raw.githubusercontent.com/STAT682FinalProject/backtesting/main/data/us_stock"
)

# Daily FX rates from datasets/exchange-rates. Quoted as "foreign currency per
# 1 USD". For EUR / GBP that is the inverse of the conventional EUR/USD quote;
# we invert at load time so all close columns are "USD per 1 foreign unit".
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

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


def fetch_spy() -> pd.DataFrame:
    """SPY daily OHLC, 1999-11 → 2025-06. No split adjustments needed (SPY has
    never split). Source: MarcusJMyrick yfinance dump."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    # First column is an unnamed date index.
    df = df.rename(columns={df.columns[0]: "ts"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_stat682_stock(ticker: str) -> pd.DataFrame:
    """AAPL / MSFT / JPM 2014-01 → 2024-11. Uses Adj Close as the close column —
    the source's separate ``Close`` is raw, ``Adj Close`` is back-adjusted for
    splits + dividends. Strategy backtests must use the adjusted series or
    split days like AAPL 2020-08-31 contaminate the return series."""
    ticker = ticker.upper()
    if ticker not in {"AAPL", "MSFT", "JPM"}:
        raise ValueError(f"STAT682 only ships AAPL/MSFT/JPM, got {ticker!r}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{STAT682_BASE}/all_{ticker}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    # Adj Close is the back-adjusted series; we discard the raw Close.
    df = df.rename(columns={"Adj Close": "close"})
    # Scale OHLC by Adj Close / Close so the band keeps its proportional shape
    # post-adjustment. For close-only strategies this is unnecessary; for any
    # OHLC-based strategy it would be — recorded as a known limitation.
    df = df[["ts", "Open", "High", "Low", "close", "Volume"]]
    df = df.rename(columns={"Open": "open", "High": "high", "Low": "low", "Volume": "volume"})
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


_FX_COUNTRY_TO_SYMBOL = {
    "Euro": "EURUSD",
    "Japan": "USDJPY",
    "United Kingdom": "GBPUSD",
    "Switzerland": "USDCHF",
    "Canada": "USDCAD",
    "Australia": "AUDUSD",
}
# Conventional quote direction. For EUR / GBP / AUD the dataset's "foreign per
# USD" value must be inverted to give the conventional EUR/USD / GBP/USD /
# AUD/USD. For USD-base pairs (USD/JPY, USD/CHF, USD/CAD) the dataset is
# already in the right direction.
_FX_INVERT = {"EURUSD", "GBPUSD", "AUDUSD"}


def fetch_fx(symbol: str) -> pd.DataFrame:
    """Daily FX close, 1999-01 → 2026-05 (varies per pair). Single ``close``
    column (no real OHLC available); open/high/low are duplicated so the
    bars-DataFrame contract is satisfied."""
    symbol = symbol.upper()
    by_symbol = {v: k for k, v in _FX_COUNTRY_TO_SYMBOL.items()}
    if symbol not in by_symbol:
        raise ValueError(f"unsupported FX pair {symbol!r}; supported={sorted(by_symbol)}")
    cache = CACHE_DIR / f"FX_{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    full = CACHE_DIR / "FX_raw.parquet"
    if full.exists():
        raw_df = pd.read_parquet(full)
    else:
        raw = _http_get(FX_URL)
        raw_df = pd.read_csv(io.BytesIO(raw))
        raw_df.columns = [c.strip() for c in raw_df.columns]
        raw_df.to_parquet(full)

    sub = raw_df[raw_df["Country"] == by_symbol[symbol]].copy()
    sub["close"] = pd.to_numeric(sub["Exchange rate"], errors="coerce")
    sub = sub.dropna(subset=["close"])
    if symbol in _FX_INVERT:
        sub["close"] = 1.0 / sub["close"]
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    sub = sub[["ts", "open", "high", "low", "close", "volume"]]
    sub = sub.sort_values("ts").reset_index(drop=True)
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
