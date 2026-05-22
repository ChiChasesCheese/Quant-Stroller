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
  - ``SteelCerberus/us-market-data`` (composite US equity total-return index,
    1885 → present, ``Adjusted Close`` column splices S&P 500 with SPY
    dividend-adjusted close from 2023-06; close-only, no OHLC). Treat as the
    "SPY proxy" within this sandbox.
  - ``datasets/exchange-rates`` (Federal Reserve H.10 mirror), daily FX
    rates for 22 currencies vs USD, 1971 → present. Rates are
    "foreign-currency-per-USD" except for Euro (USD-per-EUR-style — the
    actual file column is reciprocal-ed for Euro to match the standard
    EUR/USD convention; here we leave it as published, which means
    interpreting positions as "long the foreign currency vs USD" requires
    inverting the sign of returns for the foreign-per-USD series).
    For close-to-close strategies that don't care about absolute direction
    (TurnOfMonth, BollingerReversion, ...) the orientation is irrelevant —
    we just need a clean price series.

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
US_MARKET_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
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


def fetch_us_market() -> pd.DataFrame:
    """SteelCerberus composite US market total-return index.

    Returns bars DataFrame keyed by ``ts``, ``close`` = ``Adjusted Close``
    (the total-return-adjusted level). Since this index splices S&P 500
    cash with SPY total return, OHLC and volume are not available — we
    synthesize ``open=high=low=close`` for the strategy ABC contract.
    Close-to-close strategies are insensitive to this synthesis.
    """
    cache = CACHE_DIR / "US_MARKET.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(US_MARKET_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df = df[["ts", "Adjusted Close"]].rename(columns={"Adjusted Close": "close"})
        df = df.dropna(subset=["close"]).copy()
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]]
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily Federal Reserve H.10 FX rate for one country vs USD.

    ``country`` is the human label used in the source CSV (e.g.
    "Japan", "United Kingdom", "Switzerland", "Euro"). Rows with NaN
    rates (foreign or US holidays) are dropped — this is the standard
    treatment that turns the calendar-irregular file into a clean
    trading-day-only time series.

    Returns bars DataFrame keyed by ``ts``, ``close`` = exchange rate
    (foreign-currency-per-USD by the H.10 convention, with the
    Euro/UK series published in the inverse for legacy reasons —
    direction is not relevant for symmetric strategies).
    """
    safe = country.lower().replace(" ", "_")
    cache = CACHE_DIR / f"FX_{safe}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df = df[df["Country"] == country].copy()
        if df.empty:
            raise RuntimeError(f"No FX rows for {country!r} in source file")
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df = df.rename(columns={"Exchange rate": "close"})
        df = df.dropna(subset=["close"]).copy()
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]]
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
