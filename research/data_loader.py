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
  - ``willhjw/big_movers`` (MIT licence) for *adjusted* daily OHLC of a few
    hundred US single names — the file naming convention is
    ``collected_stocks/<TICKER>.csv`` with columns
    ``[index, date, open, high, low, close, volume]``. The repo's purpose
    is single-name biggest-mover screening but the underlying data is
    standard daily OHLC. SPY / QQQ / IWM are not present, but most
    liquid single names (AAPL, AMZN, NVDA, GOOGL, META, AMD, NFLX, BAC, ...)
    are.
  - ``datasets/exchange-rates`` (PDDL licence) for the US Federal
    Reserve daily exchange rates: Euro, Japan, UK, Switzerland, Canada,
    Australia, etc. against the USD.

These cover at least 2010→present for stocks, 1999→present for FX
(EUR), 2010→present for crypto. Files are cached under
``research/data/<symbol>.parquet`` so subsequent runs do not re-pull.
To force a re-pull, delete the parquet file.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
BIG_MOVERS_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main/collected_stocks"
EXCHANGE_RATES_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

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


def fetch_stock(ticker: str) -> pd.DataFrame:
    """Fetch a US single-name daily OHLC bar series from willhjw/big_movers.

    The repo's CSVs come in two coexisting schemas:

      schema A (most tickers): a header line
          ``Unnamed: 0, DateTime, Open, High, Low, Close, Volume``
          and rows like ``0.0, 2000-01-04, 0.96, 0.98, ...`` — ISO dates.
      schema B (e.g. TSLA): a header line
          ``DateTime, Open, High, Low, Close, Volume``
          and rows like ``01/02/2013, 2.33, 2.36, ...`` — US-style dates,
          and rows are *sorted by month/day before year*, not
          chronologically.

    We auto-detect by reading the header, normalize to the bar shape
    ``[ts, open, high, low, close, volume]`` with UTC-aware ts, and
    sort chronologically by ts.

    Cache: ``research/data/<TICKER>.parquet``. To refresh, delete and
    re-run.
    """
    cache = CACHE_DIR / f"{ticker.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    url = f"{BIG_MOVERS_BASE}/{ticker.upper()}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # Drop the unnamed leading index column if present.
    if "Unnamed: 0" in df.columns:
        df = df.drop(columns=["Unnamed: 0"])

    expected = {"DateTime", "Open", "High", "Low", "Close", "Volume"}
    missing = expected - set(df.columns)
    if missing:
        raise RuntimeError(
            f"willhjw CSV for {ticker} missing columns {sorted(missing)}; got {list(df.columns)}"
        )

    date_str = df["DateTime"].astype(str)
    ts_iso = pd.to_datetime(date_str, format="%Y-%m-%d", utc=True, errors="coerce")
    ts_us = pd.to_datetime(date_str, format="%m/%d/%Y", utc=True, errors="coerce")
    df = df.assign(ts=ts_iso.fillna(ts_us))
    df = df.dropna(subset=["ts", "Close"])
    df = df.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.astype({"open": float, "high": float, "low": float, "close": float, "volume": float})
    df = df.sort_values("ts").drop_duplicates(subset=["ts"], keep="last")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Fetch FRED daily exchange rates for one currency against the USD.

    The ``datasets/exchange-rates`` redistribution quotes every currency
    in the same direction: *foreign currency per USD*. So Euro = 0.86,
    Japan = 145.2, United Kingdom = 0.74. We invert to "USD per
    foreign" so that an EUR/USD reading near 1.16 and a JPY/USD reading
    near 0.0069 are directly comparable. After inversion, a +1% return
    means *the foreign currency strengthened by 1%* across the panel —
    which is the natural sign convention for a long-foreign / short-USD
    basket strategy.

    Args:
        country: a country name string as it appears in the dataset,
            e.g. ``"Euro"``, ``"Japan"``, ``"United Kingdom"``,
            ``"Switzerland"``, ``"Australia"``, ``"Canada"``.

    Returns:
        Bars frame with columns ``[ts, open, high, low, close, volume]``.
        OHLC are synthesized from close (the FRED H.10 series publishes
        a single fix per day); strategies operating only on close are
        unaffected.
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    raw = _http_get(EXCHANGE_RATES_URL)
    big = pd.read_csv(io.BytesIO(raw))
    if country not in set(big["Country"].unique()):
        raise RuntimeError(f"Country {country!r} not in FRED daily rates dataset")
    sub = big[big["Country"] == country].copy()
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True, errors="coerce")
    sub = sub.dropna(subset=["ts"])
    rate = pd.to_numeric(sub["Exchange rate"], errors="coerce")
    sub["close"] = rate.where(rate > 0, np.nan)
    sub = sub.dropna(subset=["close"])
    # The dataset uniformly quotes "FX per USD"; invert to "USD per FX"
    # so a +1% return means the foreign currency strengthened.
    sub["close"] = 1.0 / sub["close"]
    sub = sub.sort_values("ts")[["ts", "close"]]
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out: pd.DataFrame = sub[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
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
