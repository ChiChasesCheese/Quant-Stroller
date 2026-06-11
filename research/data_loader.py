"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The redistributable daily sources that work from inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) — crypto reference rates (``PriceUSD``).
  - ``datasets/finance-vix`` (PDDL licence) — CBOE VIX daily OHLC.
  - ``willhjw/big_movers`` — daily OHLC for SPY (2000-2025) and individual
    stocks AAPL/AMZN/NVDA/AMD/BAC/META/MA/TSLA/F/BABA (2000-2026, where
    listed). Source-attributed to Investing.com via yfinance-like scrape.
  - ``datasets/exchange-rates`` (PDDL licence) — daily USD-quoted FX
    spot for ~22 currencies (Federal Reserve H.10 series).

Files are cached under ``research/data/<symbol>.parquet`` so subsequent
runs do not re-pull. To force a re-pull, delete the parquet file.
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
BIG_MOVERS_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main"
EXRATE_URL = (
    "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"
)

# Tickers known to exist in big_movers/collected_stocks (2000-2026 daily OHLC).
BIG_MOVERS_TICKERS = frozenset(
    {"AAPL", "AMD", "AMZN", "BABA", "BAC", "F", "MA", "META", "NVDA", "SLV", "TSLA"}
)

# datasets/exchange-rates "Country" labels (Fed H.10 series). All quoted
# as foreign-currency-per-USD (EUR per USD, JPY per USD, GBP per USD, etc.).
# We keep the source convention; pairs trading is invariant to whether we
# go USD/EUR vs EUR/USD as long as the convention is consistent.
EXRATE_COUNTRY = {
    "EUR": "Euro",
    "JPY": "Japan",
    "GBP": "United Kingdom",
    "CAD": "Canada",
    "AUD": "Australia",
    "CHF": "Switzerland",
    "NZD": "New Zealand",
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


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


def fetch_spy() -> pd.DataFrame:
    """Daily SPY OHLC from willhjw/big_movers (2000-06 to 2026-03)."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{BIG_MOVERS_BASE}/SPY%20Historical%20Data.csv"
    raw = _http_get(url, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={"datetime": "ts"})
    df["ts"] = pd.to_datetime(df["ts"], format="%m/%d/%Y", utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_us_stock(ticker: str) -> pd.DataFrame:
    """Daily OHLC for a US ticker from willhjw/big_movers/collected_stocks.

    The repo's coverage list is finite — only the tickers in
    ``BIG_MOVERS_TICKERS`` are guaranteed. Other names raise.
    """
    if ticker not in BIG_MOVERS_TICKERS:
        raise ValueError(
            f"{ticker!r} not in known big_movers tickers: "
            f"{sorted(BIG_MOVERS_TICKERS)}"
        )
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{BIG_MOVERS_BASE}/collected_stocks/{ticker}.csv"
    raw = _http_get(url, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={"datetime": "ts"})
    df = df.dropna(subset=["ts"])
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(code: str) -> pd.DataFrame:
    """Daily USD-quoted FX from datasets/exchange-rates (Fed H.10).

    Returns ``close`` as *foreign-currency-per-USD* — i.e. the source's
    raw quote. EUR = 0.86 means 0.86 EUR per USD (EUR/USD ~ 1.16).
    JPY = 159 means 159 JPY per USD. Pairs trading is invariant to this
    convention as long as it is consistent across legs.
    """
    code = code.upper()
    if code not in EXRATE_COUNTRY:
        raise ValueError(f"{code!r} not in supported FX codes: {sorted(EXRATE_COUNTRY)}")
    cache = CACHE_DIR / f"FX_{code}_perUSD.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    raw = _http_get(EXRATE_URL, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    sub = df[df["Country"] == EXRATE_COUNTRY[code]].copy()
    sub = sub.dropna(subset=["Exchange rate"])
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
    rate = sub["Exchange rate"].astype(float)
    sub["close"] = rate
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = sub[["ts", "open", "high", "low", "close", "volume"]].copy()
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out
