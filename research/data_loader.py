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
# US equity ETF daily OHLC, MIT-licensed Yahoo-Finance-derived cache.
# Covers SPY, QQQ, IWM, TLT, GLD, XLF, XLE, XLK, XLY, and dozens of others.
# Window: 2019-01-02 to 2025-05-02.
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


def fetch_etf(symbol: str) -> pd.DataFrame:
    """Fetch a US equity ETF from the brownbear symbol-cache.

    Returns bars with columns ``ts, open, high, low, close, volume`` in UTC.
    The cache uses Yahoo's *adjusted close* in the ``Adj Close`` column,
    which is what we want for total-return backtests on dividend-paying
    ETFs — we map ``Adj Close`` → ``close`` and rescale OHLC by the same
    adjustment factor to preserve intraday relations.
    """
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    url = f"{BROWNBEAR_BASE}/{symbol}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    if "Adj Close" not in df.columns:
        raise RuntimeError(f"brownbear CSV for {symbol} is missing 'Adj Close'")
    # Build a per-row adjustment factor = adj_close / close.  For ETFs
    # without dividends this is 1.0; for SPY/TLT it deflates older OHLC
    # to be consistent with the most-recent adjusted price level.
    factor = df["Adj Close"] / df["Close"]
    out = (
        pd.DataFrame(
            {
                "ts": pd.to_datetime(df["Date"], utc=True),
                "open": (df["Open"] * factor).astype(float),
                "high": (df["High"] * factor).astype(float),
                "low": (df["Low"] * factor).astype(float),
                "close": df["Adj Close"].astype(float),
                "volume": df["Volume"].astype(float),
            }
        )
        .sort_values("ts")
        .reset_index(drop=True)
    )
    out.to_parquet(cache)
    return out


def fetch_panel(symbols: list[str]) -> pd.DataFrame:
    """Fetch each symbol and stitch into a wide (ts x symbol) close panel.

    The intersection of trading days is taken (inner join on ts), which
    for US ETFs is the NYSE trading calendar for every symbol — they
    all share it.
    """
    frames = []
    for s in symbols:
        bars = fetch_etf(s)
        frames.append(bars.set_index("ts")["close"].rename(s))
    panel = pd.concat(frames, axis=1, join="inner")
    panel.index = pd.DatetimeIndex(panel.index)
    return panel


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
