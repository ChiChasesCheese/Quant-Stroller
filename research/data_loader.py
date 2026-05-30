"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``hackingthemarkets/datasets`` (MIT) for SPY 2010-2019 daily OHLCV.
  - ``FarhanAli97/<TICKER>-Stock-Data-...`` for US single-name daily OHLCV
    through 2024-11. Covers AAPL, MSFT, GOOG, AMZN, INTC, NVDA, META, CRM,
    ADBE — sufficient for a cross-sectional US large-cap tech basket.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.
"""

from __future__ import annotations

import io
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
SPY_URL = "https://raw.githubusercontent.com/hackingthemarkets/datasets/master/spy.csv"

# FarhanAli97 publishes one repo per US ticker with the file at repo root.
# Filenames are awkward but stable; URL-encoding handles the spaces / parens.
US_STOCK_URLS: dict[str, tuple[str, str]] = {
    # ticker -> (repo, filename)
    "AAPL": (
        "Apple-AAPL-Stock-Data-1980-to-December-2024",
        "Apple (AAPL) From 1980 To Dec-2024.csv",
    ),
    "MSFT": (
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024",
        "Microsoft (MSFT) From 1986 To Dec-2024.csv",
    ),
    "GOOG": (
        "GOOGLE-GOOG-From-Aug-2004-To-Nov-2024",
        "GOOGLE (GOOG) From Aug-2004 To Nov-2024.csv",
    ),
    "AMZN": (
        "Amazon-AMZN-Stock-Data-1997-to-December-2024",
        "Amazon (AMZN) From 1997 To Dec-2024.csv",
    ),
    "INTC": (
        "Intel-INTC-Stock-Data-1971-to-December-2024",
        "Intel (INTC) From 1971 To Dec-2024.csv",
    ),
    "NVDA": (
        "NVIDIA-NVDA-Stock-Data-1999-to-December-2024",
        "NVIDIA (NVDA) From 1999 To Dec-2024.csv",
    ),
    "META": (
        "Meta-Platforms-META-Stock-Data-2012-to-December-2024",
        "META From 2012 To Dec-2024.csv",
    ),
    "CRM": (
        "Salesforce-CRM-Stock-Data-2004-to-December-2024",
        "Salesforce (CRM) From 2004 To Dec-2024.csv",
    ),
    "ADBE": (
        "Adobe-ADBE-Stock-Data-1986-to-December-2024",
        "Adobe (ADBE) From 1986 To Dec-2024.csv",
    ),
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


def fetch_us_stock(ticker: str) -> pd.DataFrame:
    """Daily OHLCV for a US single-name from FarhanAli97 GitHub-hosted CSVs.

    Returns a frame with columns [ts, open, high, low, close, volume],
    ts as tz-aware UTC. The source files have ``Date`` formatted as
    ISO-8601 with an Eastern-time offset; we convert to UTC and drop
    the time-of-day part to keep the daily-bar invariant.
    """
    ticker = ticker.upper()
    if ticker not in US_STOCK_URLS:
        raise KeyError(f"No registered URL for ticker {ticker!r}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    repo, fname = US_STOCK_URLS[ticker]
    url = f"https://raw.githubusercontent.com/FarhanAli97/{repo}/main/{urllib.parse.quote(fname)}"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower().strip() for c in df.columns]
    if "date" not in df.columns:
        raise RuntimeError(f"Missing 'Date' column for {ticker}: {df.columns.tolist()!r}")
    # Strip any timezone info embedded in the date string (e.g.
    # "1980-12-12 00:00:00-05:00") and pin to UTC midnight for daily bars.
    df["ts"] = pd.to_datetime(df["date"], utc=True).dt.normalize()
    for col in ("open", "high", "low", "close", "volume"):
        if col not in df.columns:
            raise RuntimeError(f"Missing '{col}' for {ticker}: {df.columns.tolist()!r}")
        df[col] = df[col].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.dropna(subset=["close"]).sort_values("ts").drop_duplicates("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_spy() -> pd.DataFrame:
    """Daily SPY OHLCV (2010-2019) from hackingthemarkets/datasets.

    Only ten years and stops at end-2019, so it cannot anchor a 2022-bear
    regime test by itself — kept as a baseline benchmark.
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True).dt.normalize()
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_us_basket(tickers: list[str]) -> pd.DataFrame:
    """Wide close panel (ts x ticker) for a list of US single-names.

    Uses outer-join on ts; columns with no data before listing remain NaN
    until the first valid close, which is the convention all PortfolioEngine
    strategies in this repo handle natively.
    """
    frames: dict[str, pd.Series] = {}
    for tk in tickers:
        df = fetch_us_stock(tk)
        s = df.set_index("ts")["close"].astype(float)
        s.name = tk
        frames[tk] = s
    panel = pd.concat(frames.values(), axis=1, join="outer").sort_index()
    panel.columns = list(frames.keys())
    return panel


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
