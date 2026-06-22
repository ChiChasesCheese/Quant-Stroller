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
# willhjw/big_movers ships a continuously-updated SPY daily OHLC CSV
# (mm/dd/yyyy format) covering 2000-01-03 through the most recent
# trading day. Verified in-sandbox 2026-06-22 to extend to 2026-03-20.
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
# Federal Reserve H.10 daily exchange rates (committed daily by the
# OKFN ``datasets`` org). Range: 1971-01-04 → present (within a few
# trading days). Country column key: "Euro" (EUR per USD), "Japan"
# (JPY per USD), "United Kingdom" (GBP per USD), "Switzerland",
# "Canada", "Australia". For US-quoted majors (EUR/USD, GBP/USD)
# we invert the H.10 rate; for inverse-quoted (USD/JPY, USD/CHF,
# USD/CAD) we use it as-is.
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
    """Daily SPY OHLC from willhjw/big_movers (volume included). UTC bars."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPY_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        df["ts"] = pd.to_datetime(df["DateTime"], format="%m/%d/%Y", utc=True)
        df = df[["ts", "Open", "High", "Low", "Close", "Volume"]].copy()
        df.columns = ["ts", "open", "high", "low", "close", "volume"]
        df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


# Mapping from common FX symbol → (FRB H.10 country key, invert flag).
# invert=True means H.10 rate is USD→FX (e.g. EUR per USD = 0.85), so the
# market-convention pair (EUR/USD) is 1 / H.10. invert=False means the
# H.10 quote already follows market convention (USD/JPY = 150 JPY per USD).
_FX_KEYS: dict[str, tuple[str, bool]] = {
    "EURUSD": ("Euro", True),
    "GBPUSD": ("United Kingdom", True),
    "AUDUSD": ("Australia", True),
    "NZDUSD": ("New Zealand", True),
    "USDJPY": ("Japan", False),
    "USDCHF": ("Switzerland", False),
    "USDCAD": ("Canada", False),
}


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily close for a major FX pair (FRB H.10 reference rates).

    Args:
        pair: market-convention symbol like ``EURUSD``, ``USDJPY``,
            ``GBPUSD``. See ``_FX_KEYS`` for the supported set.

    Returns:
        UTC-tz bars frame with columns [ts, open, high, low, close,
        volume]. Since H.10 is only a single 4 pm reference rate, OHLC
        are all set equal to the close and volume to 0. This is the same
        convention used by ``fetch_coin`` for crypto reference rates and
        is appropriate for close-to-close (daily) strategies.

    Raises:
        ValueError: pair not in the supported H.10 set.
    """
    if pair not in _FX_KEYS:
        raise ValueError(f"FX pair {pair!r} not supported. Choose from {sorted(_FX_KEYS)}.")
    cache = CACHE_DIR / f"FX_{pair}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        all_df = pd.read_csv(io.BytesIO(raw))
        key, invert = _FX_KEYS[pair]
        sub = all_df[all_df["Country"] == key].copy()
        if sub.empty:
            raise RuntimeError(
                f"country key {key!r} produced no rows in H.10 CSV — schema changed?"
            )
        sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
        rate = sub["Exchange rate"].astype(float)
        # H.10 publishes NaN on US holidays as a literal "NA" in the CSV
        # (parsed to NaN). Forward-fill is wrong; we drop those rows so
        # downstream pct_change skips the gap rather than fabricating a 0%.
        sub["close"] = (1.0 / rate) if invert else rate
        sub = sub.dropna(subset=["close"])
        sub["open"] = sub["close"]
        sub["high"] = sub["close"]
        sub["low"] = sub["close"]
        sub["volume"] = 0.0
        df = sub[["ts", "open", "high", "low", "close", "volume"]]
        df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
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
