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
# Traditional-market data sources, all reachable from
# ``raw.githubusercontent.com`` (the only host the agent sandbox permits).
# These supplement the crypto + VIX sources above so we can validate
# strategies against equities and FX without hitting yfinance / ccxt.
# ---------------------------------------------------------------------------

SP500_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
AAPL_URL = (
    "https://raw.githubusercontent.com/FarhanAli97/"
    "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
    "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
)
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"


def fetch_sp500_total_return() -> pd.DataFrame:
    """SteelCerberus dividends-reinvested S&P 500 daily close.

    The repo ships a single CSV combining many series. We extract the
    "Adjusted Close" column, which approximates SPY's total-return close
    (dividends reinvested at the close of the ex-date). Real-OHLC is
    not available here, so open/high/low are filled with close — fine
    for close-to-close strategies; any intraday-sensitive logic should
    not use this series.

    Range: 1885 -> present, daily, US-trading-day calendar.
    """
    cache = CACHE_DIR / "SP500_TR.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SP500_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        if "Adjusted Close" not in df.columns:
            raise RuntimeError("'Adjusted Close' missing in SteelCerberus CSV")
        df = df[["Date", "Adjusted Close"]].rename(
            columns={"Date": "ts", "Adjusted Close": "close"}
        )
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df = df.dropna(subset=["close"]).copy()
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_aapl() -> pd.DataFrame:
    """Apple Inc. daily OHLC, IPO (1980-12-12) through 2024-11-29.

    Source: Yahoo Finance via FarhanAli97 GitHub mirror. Real OHLC,
    real volume, splits/dividends are already adjusted on the
    upstream source.
    """
    cache = CACHE_DIR / "AAPL.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(AAPL_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        df = df.rename(columns={c: c.lower() for c in df.columns})
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df = df.dropna(subset=["close"])
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx_rate(country: str) -> pd.DataFrame:
    """Foreign-currency-per-USD daily series from datasets/exchange-rates
    (Federal Reserve H.10 standardized to "foreign per USD").

    Args:
        country: country name as it appears in the CSV (e.g. "Euro",
            "United Kingdom", "Japan", "Canada", "Australia").

    Returns:
        Bars DataFrame with close = foreign per USD. open/high/low = close;
        volume = 0.

    A rising series here means a weakening foreign currency. For an
    EUR/USD-style quote (USD per FC), invert to ``1.0 / close``
    downstream.
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        long_df = pd.read_csv(io.BytesIO(raw))
        long_df.columns = [c.strip() for c in long_df.columns]
        df = long_df[long_df["Country"] == country].copy()
        if df.empty:
            raise RuntimeError(
                f"Country '{country}' not found in FX dataset. "
                "Check exact spelling vs the Country column."
            )
        df = df.rename(columns={"Date": "ts", "Exchange rate": "close"})
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df = df.dropna(subset=["close"]).copy()
        df["close"] = df["close"].astype(float)
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df
