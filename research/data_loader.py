"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``willhjw/big_movers`` (Apache-2.0) for SPY daily OHLCV (2000-06 to
    2025-09). This is the single equity-OHLC source available inside
    the allowlist that we have located so far. Originally identified
    during the 2026-06 vol-managed validation; previous BBReversion
    note noted the absence of any such source.
  - ``datasets/exchange-rates`` (PDDL) for daily FX close prices from
    the U.S. Federal Reserve H.10 release, 1971 to present (close-only,
    not OHLC). Coverage: Euro, Japan, United Kingdom, Canada,
    Switzerland, Australia, and others. Quoted as USD per foreign
    currency for some pairs (United Kingdom, Euro) and foreign per USD
    for others (Japan, Canada) — see ``fetch_fx`` for the convention.
  - ``coinmetrics/data`` (MIT) for crypto reference rates ``PriceUSD``,
    synthesized to OHLC = close.
  - ``datasets/finance-vix`` (PDDL) for the CBOE VIX daily OHLC.

These cover the 5-year horizon (and much more) the task requires across
equities, FX, crypto, and the volatility index.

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


def fetch_spy() -> pd.DataFrame:
    """SPY daily OHLCV from willhjw/big_movers (2000-06 through 2025-09).

    Source CSV columns: DateTime, Open, High, Low, Close, Volume — quoted
    in MM/DD/YYYY. Returns a frame with ts (UTC), open, high, low, close,
    volume — the standard repo bar schema. Sorted ascending by ts.
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPY_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df = df.rename(columns={"datetime": "date"})
        df["ts"] = pd.to_datetime(df["date"], format="%m/%d/%Y", utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


# FX convention in datasets/exchange-rates: ALL currencies are quoted as
# "units of foreign currency per 1 USD" (i.e. USD strength). For example
# Euro = 0.86 in 2025 means 0.86 EUR per 1 USD, i.e. EUR/USD market quote
# ~ 1/0.86 ~ 1.16 USD per EUR. To make the returned series match the
# conventional market quote for the named pair, we invert when needed.
#
# The vol-managed strategy only uses pct_change variance, which is
# essentially invariant to inversion at small returns (Var(-r/(1+r))
# differs from Var(r) by O(r) at typical FX daily moves of ~0.5 %), so
# the practical impact of getting the convention "wrong" is negligible —
# but we get it right for cleanliness.
_FX_COUNTRIES = {
    "EURUSD": ("Euro", True),  # invert: market is USD per EUR
    "GBPUSD": ("United Kingdom", True),  # invert: market is USD per GBP
    "AUDUSD": ("Australia", True),  # invert: market is USD per AUD
    "USDJPY": ("Japan", False),  # source already JPY per USD
    "USDCAD": ("Canada", False),  # source already CAD per USD
    "USDCHF": ("Switzerland", False),  # source already CHF per USD
}


def fetch_fx(symbol: str) -> pd.DataFrame:
    """Daily FX rate from datasets/exchange-rates, 1971-present (FRED H.10 derived).

    Args:
        symbol: one of ``EURUSD``, ``GBPUSD``, ``AUDUSD``, ``USDJPY``,
            ``USDCAD``, ``USDCHF``. The returned ``close`` matches the
            usual market quote for the pair (e.g. EURUSD = USD per EUR
            ~ 1.16 in mid-2025).

    Returns:
        Bars frame with ts (UTC), open=high=low=close (only close is
        available from this source — band / intraday-OHLC strategies will
        need a different source), volume=0.0.
    """
    if symbol not in _FX_COUNTRIES:
        raise ValueError(f"Unsupported FX symbol: {symbol!r}")
    country, invert = _FX_COUNTRIES[symbol]

    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        full = pd.read_csv(io.BytesIO(raw))
        # Filter to the country, drop NaN/holiday gaps.
        sub = full[full["Country"] == country].copy()
        sub = sub.dropna(subset=["Exchange rate"])
        sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
        rate = sub["Exchange rate"].astype(float)
        if invert:
            rate = 1.0 / rate
        sub["close"] = rate
        sub["open"] = sub["close"]
        sub["high"] = sub["close"]
        sub["low"] = sub["close"]
        sub["volume"] = 0.0
        df = (
            sub[["ts", "open", "high", "low", "close", "volume"]]
            .sort_values("ts")
            .reset_index(drop=True)
        )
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
