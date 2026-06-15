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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"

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


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily FX rate from the H.10 Federal Reserve dataset, mirrored on
    datasets/exchange-rates (PDDL licence).

    ``country`` is the human-readable string used in the upstream CSV's
    ``Country`` column (e.g. ``"Euro"``, ``"United Kingdom"``, ``"Japan"``,
    ``"Australia"``, ``"New Zealand"``, ``"Canada"``, ``"Switzerland"``).
    Returns a frame with ``[ts, open, high, low, close, volume]`` columns,
    OHL set equal to close (the H.10 series is reference-noon-only, no
    intraday OHLC). volume = 0 (FX volume is not tracked centrally).

    Quote convention (Fed H.10):
      - Quoted as USD per foreign currency: Euro, United Kingdom, Australia,
        New Zealand.
      - Quoted as foreign currency per USD: everyone else (Japan, Switzerland,
        Canada, Sweden, Norway, Mexico, Brazil, etc.).
    Pairs trading is invariant to the convention as long as both legs are
    quoted consistently (we always work in log space, so reciprocals just
    negate the log price).
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        big = pd.read_csv(io.BytesIO(raw))
        sub = big[big["Country"] == country].copy()
        if sub.empty:
            raise RuntimeError(f"FX country '{country}' not found in upstream CSV")
        sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
        sub = sub.dropna(subset=["Exchange rate"])
        df = pd.DataFrame(
            {
                "ts": sub["ts"].to_numpy(),
                "open": sub["Exchange rate"].to_numpy(dtype=float),
                "high": sub["Exchange rate"].to_numpy(dtype=float),
                "low": sub["Exchange rate"].to_numpy(dtype=float),
                "close": sub["Exchange rate"].to_numpy(dtype=float),
                "volume": 0.0,
            }
        )
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_spy() -> pd.DataFrame:
    """Daily SPY OHLCV from willhjw/big_movers (MIT licence community mirror).

    Covers 2000-06-12 through ~present. The upstream CSV is
    descending-by-date with US-style ``MM/DD/YYYY`` formatting.
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPY_URL)
        big = pd.read_csv(io.BytesIO(raw))
        big.columns = [c.strip() for c in big.columns]
        big["ts"] = pd.to_datetime(big["DateTime"], format="%m/%d/%Y", utc=True)
        df = pd.DataFrame(
            {
                "ts": big["ts"].to_numpy(),
                "open": big["Open"].to_numpy(dtype=float),
                "high": big["High"].to_numpy(dtype=float),
                "low": big["Low"].to_numpy(dtype=float),
                "close": big["Close"].to_numpy(dtype=float),
                "volume": big["Volume"].to_numpy(dtype=float),
            }
        )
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
