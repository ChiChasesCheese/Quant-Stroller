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
  - ``QuantConnect/Lean`` (Apache-2.0) for US-equity daily OHLC of a small
    set of liquid ETFs / mega-caps (SPY, QQQ, IWM, AAPL, GOOG, EEM, ...),
    coverage 1998-01 → 2021-03. Lean stores raw un-adjusted prices in
    1/10000-dollar units, so we forward-adjust splits before caching.
  - ``ejtraderLabs/historical-data`` (no explicit licence; appears
    derived from MetaTrader history files) for daily forex OHLC of
    EUR/USD, USD/JPY, GBP/USD over 2012-12 → 2022-03. Prices are stored
    as integer ticks (x100000), which we rescale.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.
"""

from __future__ import annotations

import io
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
LEAN_BASE = "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/equity/usa/daily"
EJTRADER_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"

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


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Lean US-equity daily OHLC. Coverage 1998-01 → 2021-03 for ~10 liquid
# tickers. Raw Lean prices are split-unadjusted; we forward-adjust per
# a hardcoded split table (the heuristic detector in the unreleased
# pairs-trading branch was unnecessary for SPY/QQQ/IWM, the symbols this
# loader actually targets).
# ---------------------------------------------------------------------------

KNOWN_SPLIT_DATES: dict[str, list[str]] = {
    "spy": [],
    "qqq": [
        "2000-03-20",  # Lean unit-of-quote change (NDX/40 -> shares)
        "2011-03-23",  # QQQQ -> QQQ ticker rebrand discontinuity
    ],
    "iwm": [
        "2005-06-09",  # 2:1
    ],
    "aapl": [
        "2000-06-21",
        "2005-02-28",
        "2014-06-09",
        "2020-08-31",
    ],
}


def _apply_known_splits(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Forward-adjust prices for hardcoded split / data-discontinuity dates.

    For each date d in ``KNOWN_SPLIT_DATES[ticker]``, multiply all bars
    strictly before d by the *observed* ratio ``close[d] / close[d-1]``.
    Using the empirical ratio (rather than a clean 1/2, 1/4, ...) absorbs
    Lean-specific quirks alongside true splits."""
    dates = KNOWN_SPLIT_DATES.get(ticker.lower(), [])
    if not dates:
        return df
    out = df.copy().reset_index(drop=True)
    factor = np.ones(len(out))
    for date_str in dates:
        ts_target = pd.Timestamp(date_str, tz="UTC")
        match = out.index[out["ts"] >= ts_target]
        if match.empty:
            continue
        idx = int(match.min())
        if idx < 1:
            continue
        ratio = float(out["close"].iloc[idx]) / float(out["close"].iloc[idx - 1])
        factor[:idx] *= ratio
    for col in ("open", "high", "low", "close"):
        out[col] = out[col].to_numpy() * factor
    return out


def fetch_lean_daily(ticker: str, split_adjust: bool = True) -> pd.DataFrame:
    """Fetch a Lean daily OHLC zip for a US-equity ticker (case-insensitive).

    Returns the canonical bars frame (UTC ts, open/high/low/close/volume).
    Coverage: roughly 1998-01-02 → 2021-03-31.
    """
    cache = CACHE_DIR / f"lean_{ticker.lower()}{'_adj' if split_adjust else '_raw'}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{LEAN_BASE}/{ticker.lower()}.zip"
    raw = _http_get(url, timeout=60.0)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".csv")]
        if not names:
            raise RuntimeError(f"no CSV inside {url}")
        with zf.open(names[0]) as fh:
            df = pd.read_csv(
                fh,
                header=None,
                names=["dt", "open", "high", "low", "close", "volume"],
            )
    df["ts"] = pd.to_datetime(df["dt"].str.slice(0, 8), format="%Y%m%d", utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float) / 10_000.0
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    if split_adjust:
        df = _apply_known_splits(df, ticker)
    df.to_parquet(cache)
    return df


# ---------------------------------------------------------------------------
# ejtraderLabs forex daily OHLC. Coverage 2012-12 → 2022-03.
# Prices are stored in integer ticks (x 100000 for 5-decimal pairs like
# EURUSD, x1000 for 3-decimal JPY pairs); we rescale on read.
# ---------------------------------------------------------------------------

_FX_DIVISORS = {
    "EURUSD": 100000.0,
    "GBPUSD": 100000.0,
    "USDJPY": 1000.0,
    "AUDUSD": 100000.0,
    "USDCHF": 100000.0,
    "USDCAD": 100000.0,
}


def fetch_fx_daily(pair: str) -> pd.DataFrame:
    """Fetch a daily-bar CSV for an FX pair from ejtraderLabs/historical-data.

    Returns OHLC bars in standard quote units (e.g. 1.10935 for EURUSD).
    """
    pair = pair.upper()
    if pair not in _FX_DIVISORS:
        raise ValueError(f"Unsupported FX pair: {pair}")
    cache = CACHE_DIR / f"fx_{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{EJTRADER_BASE}/{pair}/{pair}d1.csv"
    raw = _http_get(url, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    div = _FX_DIVISORS[pair]
    out = pd.DataFrame(
        {
            "ts": df["ts"],
            "open": df["open"].astype(float) / div,
            "high": df["high"].astype(float) / div,
            "low": df["low"].astype(float) / div,
            "close": df["close"].astype(float) / div,
            "volume": df["tick_volume"].astype(float),
        }
    )
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out
