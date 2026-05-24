"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside this
allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - The "Huge Stock Market Dataset" (Boris Marjanovic, Kaggle, CC0) mirrored
    at ``neo-zhao/CMSC320_Final_Tutorial_Huge_Stock_Market_Dataset`` — daily
    OHLCV for every US stock and ETF, history start through **2017-11-10**.
    This is the only *traditional-market* (equity/ETF) daily OHLC source
    reachable from the sandbox. ``fetch_stock`` below reads it. The 2017 cutoff
    (recent yfinance is blocked) is disclosed in every research note that uses
    it; the window still spans the 2008 GFC, 2011 euro crisis and 2015-16
    selloff, giving genuine multi-regime coverage.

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
STOCKS_BASE = (
    "https://raw.githubusercontent.com/neo-zhao/"
    "CMSC320_Final_Tutorial_Huge_Stock_Market_Dataset/main"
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


def fetch_stock(symbol: str, kind: str = "Stocks") -> pd.DataFrame:
    """Daily OHLCV for a US stock/ETF from the Huge Stock Market mirror.

    Args:
        symbol: ticker (case-insensitive), e.g. ``"KO"``, ``"SPY"``.
        kind: ``"Stocks"`` for common stocks, ``"ETFs"`` for exchange-traded
            funds — the dataset splits them into two directories.

    Returns OHLCV bars (daily, UTC) with columns
    ``[ts, open, high, low, close, volume]``, sorted ascending, history start
    through 2017-11-10.
    """
    cache = CACHE_DIR / f"{symbol.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{STOCKS_BASE}/{kind}/{symbol.lower()}.us.txt"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def close_panel(symbols: dict[str, str], start: str, end: str | None = None) -> pd.DataFrame:
    """Wide (ts x ticker) close-price panel for a set of stocks/ETFs.

    Args:
        symbols: mapping ``{ticker: kind}`` where kind is ``"Stocks"``/``"ETFs"``.
        start, end: inclusive YYYY-MM-DD window (UTC).
    """
    series = {}
    for sym, kind in symbols.items():
        d = fetch_stock(sym, kind).set_index("ts")["close"]
        series[sym] = d
    close = pd.DataFrame(series)
    s = pd.Timestamp(start, tz="UTC")
    close = close[close.index >= s]
    if end is not None:
        close = close[close.index <= pd.Timestamp(end, tz="UTC")]
    return close.dropna()


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
