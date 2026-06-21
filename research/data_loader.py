"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``willhjw/big_movers`` for the **SPY** daily OHLCV history
    2000-06-08 → 2025-09 (≈ 6 600 trading days). This is the only US-listed
    equity OHLC daily source we have been able to retrieve from inside
    the sandbox allowlist and underpins the traditional-market validation
    of any strategy in this repo.
  - ``ejtraderLabs/historical-data`` for the 12 major FX pairs daily OHLC
    (EURUSD / GBPUSD / USDJPY / etc., 2012-12 → 2022-03, ≈ 2 400 daily
    bars). Note the raw CSV is in broker-scaled integers (price x 1e5
    for non-JPY pairs, x 1e3 for JPY) which we convert back to natural
    units.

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
EJTRADER_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
# FX pairs whose quotes are in JPY (rate x 1000 in the broker CSVs).
_JPY_PAIRS = {"AUDJPY", "EURJPY", "GBPJPY", "USDJPY"}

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
    """Daily SPY OHLCV from willhjw/big_movers.

    Source publishes rows newest-first with US-format dates (MM/DD/YYYY).
    We re-sort ascending, normalize to UTC midnight, and rename columns to
    the repo's canonical lowercase schema.
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    # Source column names: DateTime, Open, High, Low, Close, Volume
    df = df.rename(
        columns={
            "DateTime": "ts",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    df["ts"] = pd.to_datetime(df["ts"], format="%m/%d/%Y", utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX OHLC from ejtraderLabs/historical-data.

    The source publishes prices as integers scaled by 1e5 (or 1e3 for JPY
    pairs); convert back to natural units. ``tick_volume`` is preserved
    in the ``volume`` column.
    """
    pair = pair.upper()
    cache = CACHE_DIR / f"FX_{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{EJTRADER_BASE}/{pair}/{pair}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={"date": "ts", "tick_volume": "volume"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    scale = 1_000.0 if pair in _JPY_PAIRS else 100_000.0
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float) / scale
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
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
