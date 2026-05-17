"""Fetch and cache real daily price series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be -- disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) for the Federal Reserve H.10
    daily FX rates: 22 currencies vs USD, business days, from 1971 to
    last week. Quotes are FCU-per-USD (so ``Japan = 156.48`` means
    USD/JPY = 156.48; ``Euro = 0.8501`` means EUR per USD, i.e.
    EUR/USD = 1/0.8501 ~ 1.176). The strategy code is invariant under
    inversion (cointegration is preserved on log-prices), but for human
    readability we expose ``fetch_fx(currency, quote='direct')`` which
    returns USD-per-FCU by default.

SPY / AAPL daily OHLC still could not be fetched within the sandbox
allowlist as of this run; see ``research/meta/2026-05-07-bottlenecks.md``.
The agent task explicitly permits two FX pairs as the traditional-market
anchors and that is the path this round takes.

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

# Mapping from the Fed H.10 "Country" label to the conventional FX-market
# pair name. Direction notes: the Fed publishes FCU-per-USD for every line,
# so EUR and GBP need to be inverted to give EUR/USD, GBP/USD as quoted on
# desk; for JPY/CHF/CAD/etc. the H.10 quote is already the conventional
# USD/X notation. We standardise everything as USD-per-FCU here (so a price
# series rising means the foreign currency is strengthening vs USD).
FX_COUNTRIES = {
    "EUR": "Euro",
    "GBP": "United Kingdom",
    "AUD": "Australia",
    "NZD": "New Zealand",
    "CAD": "Canada",
    "CHF": "Switzerland",
    "JPY": "Japan",
    "SEK": "Sweden",
    "NOK": "Norway",
}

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


_FX_CACHE: pd.DataFrame | None = None


def _load_all_fx() -> pd.DataFrame:
    """Pull (and cache) the full datasets/exchange-rates daily.csv. ~6 MB."""
    global _FX_CACHE
    if _FX_CACHE is not None:
        return _FX_CACHE
    cache = CACHE_DIR / "fx_daily_all.parquet"
    if cache.exists():
        _FX_CACHE = pd.read_parquet(cache)
        return _FX_CACHE
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["Date"] = pd.to_datetime(df["Date"], utc=True)
    df = df.rename(columns={"Date": "ts", "Country": "country", "Exchange rate": "rate"})
    df = df[["ts", "country", "rate"]].dropna()
    df.to_parquet(cache)
    _FX_CACHE = df
    return df


def fetch_fx(currency: str) -> pd.DataFrame:
    """Daily price series for ``currency`` vs USD, quoted as **USD per FCU**.

    Args:
        currency: 3-letter code, must be in ``FX_COUNTRIES`` (EUR/GBP/AUD/etc).

    Returns:
        Bars DataFrame with columns ``[ts, open, high, low, close, volume]``.
        Daily resolution, business days only (no weekends), UTC-indexed.
        OHLC are all set to the same daily mid rate -- the Fed publishes one
        observation per business day, so intra-day OHLC isn't available.

    The conversion FCU->USD makes the series economically intuitive
    (price up = foreign currency strengthens) and matches the convention
    used by major-pair FX charts. It does NOT affect cointegration tests
    on log prices, which are invariant under inversion (b just flips sign).
    """
    if currency not in FX_COUNTRIES:
        raise KeyError(f"Unknown currency {currency!r}; supported: {sorted(FX_COUNTRIES)}")
    country = FX_COUNTRIES[currency]
    cache = CACHE_DIR / f"FX_{currency}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    all_fx = _load_all_fx()
    sub = all_fx[all_fx["country"] == country].sort_values("ts").copy()
    if sub.empty:
        raise RuntimeError(f"No FX rows for country={country}")
    # FCU per USD -> USD per FCU.
    sub["close"] = 1.0 / sub["rate"].astype(float)
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = sub[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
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
