"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``kalilurrahman/<TICKER>Stockdata`` (community-curated CSVs derived from
    public Yahoo Finance feeds). Cover US equities including MSFT, NVDA,
    NFLX, CRM, SBUX, KO, MA, PLTR with full OHLCV through 2026-04.
  - ``kishoreramakrishnan-ds/stock-market-analysis-aapl`` (AAPL, through
    2024-08).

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


_EQUITY_SOURCES: dict[str, tuple[str, str]] = {
    # ticker -> (raw URL, label of the file's date-format quirk)
    "MSFT": (
        "https://raw.githubusercontent.com/kalilurrahman/MSFTStockdata/main/"
        "Microsoft_stock_history.csv",
        "iso",
    ),
    "NVDA": (
        "https://raw.githubusercontent.com/kalilurrahman/NVidiaStockdata/main/"
        "NVidia_stock_history.csv",
        "iso",
    ),
    "NFLX": (
        "https://raw.githubusercontent.com/kalilurrahman/NFLXStockData/main/"
        "Netflix_stock_history.csv",
        "iso",
    ),
    "CRM": (
        "https://raw.githubusercontent.com/kalilurrahman/SalesforceStockdata/main/"
        "Salesforce_stock_history.csv",
        "iso",
    ),
    "SBUX": (
        "https://raw.githubusercontent.com/kalilurrahman/Starbucks_Stock_Data/main/"
        "Starbucks_stock_history.csv",
        "iso",
    ),
    "KO": (
        "https://raw.githubusercontent.com/kalilurrahman/Coca-ColaStockdata/main/"
        "Coca-Cola_stock_history.csv",
        "iso",
    ),
    "MA": (
        "https://raw.githubusercontent.com/kalilurrahman/MasterCardStockData/main/"
        "Mastercard_stock_history.csv",
        "iso-tz",  # has " 00:00:00-04:00" suffix
    ),
    "PLTR": (
        "https://raw.githubusercontent.com/kalilurrahman/PalantirStockdata/main/"
        "Palantir_stock_history.csv",
        "iso",
    ),
    "AAPL": (
        "https://raw.githubusercontent.com/kishoreramakrishnan-ds/"
        "stock-market-analysis-aapl/main/AAPL.csv",
        "iso",
    ),
}


def fetch_equity(ticker: str) -> pd.DataFrame:
    """Fetch a US-equity daily OHLCV bar table from a redistributable CSV.

    Returns the canonical schema: ts (UTC tz-aware), open, high, low, close,
    volume. Adj Close (when present in the upstream CSV) is dropped — for a
    daily long-or-flat trend strategy the unadjusted close + total-return
    interpretation are interchangeable over our backtest windows. (We *do*
    use the raw close throughout: dividend yields on the names we care
    about are small enough vs. price moves that the 1m/3m/6m return signs
    are unchanged.)
    """
    if ticker not in _EQUITY_SOURCES:
        raise KeyError(f"No registered equity source for {ticker!r}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url, _fmt = _EQUITY_SOURCES[ticker]
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # Normalize column names: vendor CSVs vary in case and order.
    df.columns = [c.strip() for c in df.columns]
    # Map to lower-case canonical names. kalilurrahman files have
    # "Date, Adj Close, Close, High, Low, Open, Volume" or
    # "Date, Open, High, Low, Close, Volume, Dividends, Stock Splits".
    rename = {
        "Date": "ts",
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
    }
    df = df.rename(columns=rename)
    # Parse the date string into UTC tz-aware. Mastercard's file embeds a
    # trailing US/Eastern offset; pandas handles either form when
    # ``utc=True`` is set.
    df["ts"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts", "close"]).sort_values("ts").reset_index(drop=True)
    cols = ["ts", "open", "high", "low", "close", "volume"]
    df = df[cols]
    # Cast numerics defensively; some upstream rows have stray strings.
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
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
