"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``fja05680/brownbear/symbol-cache`` — a community-maintained yfinance
    mirror with full daily OHLC + adjusted close for major US ETFs and
    stocks (SPY, QQQ, IWM, AAPL, MSFT, JPM, XLF, XLE, XLK, EFA, AGG, GLD,
    TLT, ...). Coverage roughly 2019-01-02 → 2025-05 as of this commit;
    sufficient for the 5-year-horizon validation the agent task spec
    requires for traditional-market acceptance.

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
BROWNBEAR_BASE = "https://raw.githubusercontent.com/fja05680/brownbear/master/symbol-cache"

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


def fetch_brownbear(symbol: str, *, use_adjusted: bool = True) -> pd.DataFrame:
    """Daily OHLC for a US-equity ticker from fja05680/brownbear's symbol-cache.

    The source CSV format is ``Date,Adj Close,Close,High,Low,Open,Volume`` with
    daily yfinance data. We normalize the column order to the project's
    ``[ts, open, high, low, close, volume]`` and use Adjusted Close as the
    canonical ``close`` so total-return effects (dividends, splits) are
    included — which is the correct convention for any strategy whose
    backtest equity-curve is compared to buy-and-hold benchmarks.

    Args:
        symbol: ticker, e.g. ``"SPY"``, ``"AAPL"``, ``"XLF"``.
        use_adjusted: if True (default), substitute the adjusted close into
            the ``close`` column and rescale OHLC by the same ratio so the
            high/low/open are consistent with the adjusted close. Set False
            to keep the raw (unadjusted) prices.
    """
    cache = CACHE_DIR / f"brownbear_{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{BROWNBEAR_BASE}/{symbol}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    expected = {"Date", "Adj Close", "Close", "High", "Low", "Open", "Volume"}
    missing = expected - set(df.columns)
    if missing:
        raise RuntimeError(f"brownbear CSV for {symbol} missing columns: {missing}")
    if use_adjusted:
        # Scale OHL by adj/close so they remain self-consistent
        ratio = df["Adj Close"] / df["Close"].replace(0.0, pd.NA)
        df["Open"] = df["Open"] * ratio
        df["High"] = df["High"] * ratio
        df["Low"] = df["Low"] * ratio
        df["Close"] = df["Adj Close"]
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(df["Date"], utc=True),
            "open": df["Open"].astype(float),
            "high": df["High"].astype(float),
            "low": df["Low"].astype(float),
            "close": df["Close"].astype(float),
            "volume": df["Volume"].astype(float),
        }
    )
    out = out.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
