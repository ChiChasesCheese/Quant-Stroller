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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
SP500_URL = "https://raw.githubusercontent.com/vijinho/sp500/master/csv/sp500.csv"

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 60.0, max_retries: int = 4) -> bytes:
    """Robust GET via urllib with retries on IncompleteRead / transient
    proxy errors. The agent proxy occasionally truncates the larger FX
    payload (~7 MB), so we read in chunks and verify Content-Length when
    the server provides it."""
    import time
    from http.client import IncompleteRead

    last_err: Exception | None = None
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                expected = r.headers.get("Content-Length")
                expected_len = int(expected) if expected else None
                chunks: list[bytes] = []
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    chunks.append(chunk)
                data = b"".join(chunks)
                if expected_len is not None and len(data) != expected_len:
                    raise IncompleteRead(data, expected_len - len(data))
                return data
        except (IncompleteRead, OSError) as e:
            last_err = e
            time.sleep(2.0 * (2**attempt))  # 2, 4, 8, 16
    raise RuntimeError(f"_http_get failed for {url} after {max_retries} retries: {last_err}")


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


def fetch_fx_panel(countries: list[str] | None = None) -> pd.DataFrame:
    """Daily FX panel (wide: ts x country) from ``datasets/exchange-rates``.

    Source format: long CSV with columns ``Date, Country, Exchange rate`` —
    one row per (date, country). Quote convention is **LOCAL_PER_USD** (e.g.,
    Japan column = JPY/USD ≈ 110 means $1 = 110 JPY). The source is the
    Federal Reserve H.10 release plus IMF SDR series.

    Returns a wide DataFrame indexed by ``ts`` (UTC), columns = country names.
    NaN cells are normal — pre-listing dates (Euro before 1999), weekends in
    some currencies, occasional H.10 release gaps. The caller decides how to
    handle them; we do **not** ffill here (would smear over weekends and
    inflate the autocorrelation of computed signals).
    """
    cache = CACHE_DIR / "fx_daily.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df_long = pd.read_csv(io.BytesIO(raw))
        df_long.columns = [c.strip() for c in df_long.columns]
        # 'Exchange rate' has a space; normalize to 'rate'.
        df_long = df_long.rename(columns={"Exchange rate": "rate"})
        df_long["ts"] = pd.to_datetime(df_long["Date"], utc=True)
        df = df_long.pivot(index="ts", columns="Country", values="rate").sort_index()
        df.to_parquet(cache)
    if countries is not None:
        missing = [c for c in countries if c not in df.columns]
        if missing:
            raise KeyError(f"FX countries not in dataset: {missing}")
        df = df[countries]
    return df


def fetch_sp500() -> pd.DataFrame:
    """Daily S&P 500 OHLC + Adj Close + Volume from ``vijinho/sp500``.

    Coverage 1950 → 2018 (the upstream stopped updating). Sufficient as an
    equity-correlation reference for the FX strategies in this repo. Returns
    standard quant.data schema columns: ts/open/high/low/close/volume, where
    ``close`` is the **adjusted** close (the unadjusted ``Close`` column is
    dropped so downstream return calculations don't double-count splits).
    """
    cache = CACHE_DIR / "SP500.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SP500_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df = df.rename(
            columns={
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Adj Close": "close",
                "Volume": "volume",
            }
        )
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


def slice_panel(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on a DatetimeIndex (wide panels). UTC dates as YYYY-MM-DD."""
    s = pd.Timestamp(start, tz="UTC")
    out = df.loc[df.index >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out.loc[out.index <= e]
    return out
