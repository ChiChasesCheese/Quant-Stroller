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
# Federal Reserve H.10 daily noon FX rates, kept current (1971 -> present).
# Quoted as units of *foreign currency per 1 USD*; we invert to USD-per-unit so
# "long the currency" has the intuitive sign for P&L.
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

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


def _fx_panel() -> pd.DataFrame:
    """Whole H.10 panel, pivoted to (date x country) of foreign-per-USD rates."""
    cache = CACHE_DIR / "fx_panel.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["date", "country", "rate"]
    df["date"] = pd.to_datetime(df["date"], errors="coerce", utc=True)
    df = df.dropna(subset=["date"])
    df["rate"] = pd.to_numeric(df["rate"], errors="coerce")
    piv = df.pivot_table(index="date", columns="country", values="rate", aggfunc="last")
    piv = piv.sort_index()
    piv.to_parquet(cache)
    return piv


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily USD-per-unit OHLC bars for one currency from the Fed H.10 panel.

    The H.10 file quotes foreign-currency-per-USD; we invert to USD-per-unit so
    a rising series means the currency strengthened against the dollar. Only a
    daily close is available, so OHLC are all set equal (close-to-close
    strategies only — disclosed in the research note).

    Args:
        country: H.10 country label, e.g. ``"Euro"``, ``"Australia"``,
            ``"United Kingdom"``, ``"Canada"``, ``"Norway"``, ``"Japan"``.
    """
    piv = _fx_panel()
    if country not in piv.columns:
        raise KeyError(f"{country!r} not in FX panel; have {list(piv.columns)}")
    rate = piv[country].dropna()
    usd_per_unit = 1.0 / rate
    out = pd.DataFrame(
        {
            "ts": usd_per_unit.index,
            "open": usd_per_unit.to_numpy(),
            "high": usd_per_unit.to_numpy(),
            "low": usd_per_unit.to_numpy(),
            "close": usd_per_unit.to_numpy(),
            "volume": 0.0,
        }
    )
    return out.sort_values("ts").reset_index(drop=True)


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
