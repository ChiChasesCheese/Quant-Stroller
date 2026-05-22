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
  - ``SteelCerberus/us-market-data`` (open licence) — a dividend-adjusted
    SPY-equivalent US-market total-return index, daily 1885 → present,
    plus the 3M risk-free rate. Single index, not a basket. This is the
    *only* SPY-like daily series available inside the allowlist as of this
    round; we use it as the canonical US-equity test asset.
  - ``ejtraderLabs/historical-data`` — Major-pair forex daily OHLC.
    EUR/USD coverage is Dec 2012 → March 2022, ~10 years. Prices are
    scaled by 100,000 in the source CSV (legacy MT5 export quirk); we
    rescale on load.

Cache layout: ``research/data/<symbol>.parquet`` so subsequent runs do
not re-pull. Delete the parquet to force a re-pull.

Symbol convention for the panel: ``USEQ`` for the SteelCerberus SPY-equiv,
``EURUSD`` for the forex pair, ``VIX`` for VIX, upper-case coin tickers
(``BTC``, ``ETH``...) for crypto.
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
USEQ_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
EURUSD_URL = (
    "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main/EURUSD/EURUSDd1.csv"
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
        # Source has shipped at least two date formats over its history
        # (legacy %m/%d/%Y vs current ISO %Y-%m-%d). Let pandas infer.
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_useq() -> pd.DataFrame:
    """SteelCerberus US-market total-return index (SPY-equivalent, daily).

    The source CSV provides ``Date``, ``Close``, ``Adjusted Close``, plus a
    ``Risk Free Rate`` column. ``Adjusted Close`` is the dividend-reinvested
    total-return level and is what a TSMOM signal on US equity should use
    (otherwise the 12-month return is structurally biased by ~2% of skipped
    dividends per year).

    Returns standard OHLC bars; high == low == close (single index, no
    intraday data). ``open`` is taken from the prior close to keep the
    schema legal.
    """
    cache = CACHE_DIR / "USEQ.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(USEQ_URL)
        df = pd.read_csv(io.BytesIO(raw))
        if "Adjusted Close" not in df.columns:
            raise RuntimeError("'Adjusted Close' missing from us_market_data.csv")
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df["close"] = df["Adjusted Close"].astype(float)
        # Prior-day close → open for next bar (close-to-close OHLC stub).
        df["open"] = df["close"].shift(1).fillna(df["close"])
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_eurusd() -> pd.DataFrame:
    """EUR/USD daily OHLC from ejtraderLabs/historical-data.

    Source quirk: prices are scaled by 100,000 (legacy MT5 export — the
    column is "points" not "pips"). We rescale to native units (≈1.05 at
    end of sample). Date range: 2012-12-04 → 2022-03-04, ~10 years, 2400
    observations, covering ECB QE (2015), Brexit (2016), USD strength
    (2021-22 Fed liftoff). Stops in March 2022 so no inflation-shock data.
    """
    cache = CACHE_DIR / "EURUSD.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(EURUSD_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        # MT5 source: divide by 100_000 to recover native price.
        for col in ("open", "high", "low", "close"):
            df[col] = df[col].astype(float) / 100_000.0
        df["volume"] = df["tick_volume"].astype(float)
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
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
