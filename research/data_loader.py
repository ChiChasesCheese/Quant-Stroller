"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist (verified 2026-06-19):

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``willhjw/big_movers`` for US equity / ETF daily OHLC, updated through
    2026 Q1. The "SPY Historical Data.csv" file at the repo root covers
    SPY 2000-2025; the ``collected_stocks/<ticker>.csv`` folder covers
    several hundred US single names (AAPL, NVDA, META, AMZN, TSLA, GOOGL,
    AMD, NFLX, CRM, MS, BAC, F, MA, COIN, PLTR, ZM, NFLX and more — use
    ``fetch_us_stock(ticker)``).

These cover the 2019→2026 horizon the task requires for both US equity
and crypto. The previous round (2026-05-07) reported "no SPY / AAPL OHLC
available"; that was a sandbox-mapping gap — willhjw/big_movers was
identified this round and is now wired in here.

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
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
US_STOCKS_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main/collected_stocks"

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
        # finance-vix used to be MM/DD/YYYY; switched to YYYY-MM-DD upstream.
        # Accept both with format='mixed'.
        df["ts"] = pd.to_datetime(df["date"], format="mixed", utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def _parse_mixed_date(s: pd.Series) -> pd.Series:
    """The willhjw CSVs have inconsistent date formats — some rows are
    ``YYYY-MM-DD``, others ``MM/DD/YYYY``. ``format='mixed'`` is the safe
    pandas-native way to handle both."""
    return pd.to_datetime(s, format="mixed", utc=True)


def fetch_us_etf_spy() -> pd.DataFrame:
    """Daily SPY OHLC (2000-2025+) from willhjw/big_movers."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    # Schema: DateTime, Open, High, Low, Close, Volume
    df.columns = [c.lower() for c in df.columns]
    df = df.rename(columns={"datetime": "ts"})
    df["ts"] = _parse_mixed_date(df["ts"])
    df = df[["ts", "open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    df = df.sort_values("ts").drop_duplicates(subset="ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_us_stock(ticker: str) -> pd.DataFrame:
    """Daily US single-name OHLC from willhjw/big_movers/collected_stocks/<ticker>.csv.

    Tested available tickers (not exhaustive): AAPL, MSFT, NVDA, AMD, AMZN,
    META, TSLA, GOOGL, NFLX, CRM, MS, BAC, F, MA, COIN, PLTR, ZM, PYPL,
    SHOP, UBER, SNAP, PINS. Returns the same OHLCV schema as the rest of
    the loaders. Raises if the ticker file is not present.
    """
    cache = CACHE_DIR / f"{ticker.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{US_STOCKS_BASE}/{ticker.upper()}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    # Schema: [optional Unnamed: 0], DateTime, Open, High, Low, Close, Volume
    if "datetime" not in df.columns:
        raise RuntimeError(f"{ticker}: 'DateTime' column missing in CSV")
    df = df.rename(columns={"datetime": "ts"})
    df["ts"] = _parse_mixed_date(df["ts"])
    keep = ["ts", "open", "high", "low", "close", "volume"]
    df = df[keep].dropna(subset=["close"])
    df = df.sort_values("ts").drop_duplicates(subset="ts").reset_index(drop=True)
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
