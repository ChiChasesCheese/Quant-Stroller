"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be -- disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``hackingthemarkets/datasets`` for SPY daily OHLC, covering
    2010-01-04 to 2019-12-30 (US equity ETF, ~10 yr window).
  - ``nateGeorge/simulate_leveraged_ETFs`` for QQQ daily OHLC, covering
    1999-03-10 to 2019-10-04 (NASDAQ-100 ETF, with adjusted close).

The traditional-market validation window is the SPY/QQQ overlap:
2010-01-04 -> 2019-10-04 (~9.75 years). The crypto / VIX windows extend to
2026 and are used as out-of-window robustness checks only.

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
SPY_URL = "https://raw.githubusercontent.com/hackingthemarkets/datasets/master/spy.csv"
QQQ_URL = (
    "https://raw.githubusercontent.com/nateGeorge/simulate_leveraged_ETFs/master/eod_data/QQQ.csv"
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


def fetch_spy() -> pd.DataFrame:
    """SPDR S&P 500 ETF (SPY) daily OHLCV from hackingthemarkets/datasets.

    Coverage: 2010-01-04 -> 2019-12-30 (~2516 trading days). Columns are
    already date,open,high,low,close,volume (plus dividends/splits we drop).
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPY_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_qqq() -> pd.DataFrame:
    """Invesco QQQ ETF daily OHLCV from nateGeorge/simulate_leveraged_ETFs.

    Coverage: 1999-03-10 -> 2019-10-04 (~5180 trading days). The file ships
    both raw and split/dividend-adjusted columns; we use the adjusted ones
    (``Adj_*``) which are consistent with how Yahoo / yfinance reports
    historical prices and align with the SPY series above.
    """
    cache = CACHE_DIR / "QQQ.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(QQQ_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df = df.rename(
            columns={
                "Adj_Open": "open",
                "Adj_High": "high",
                "Adj_Low": "low",
                "Adj_Close": "close",
                "Adj_Volume": "volume",
            }
        )
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df = df.sort_values("ts").reset_index(drop=True)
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
