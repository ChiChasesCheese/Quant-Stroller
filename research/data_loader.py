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

# Daily US S&P 500 close prices, kept up-to-date by a maintained dataset
# repository. Columns: Date, Close, Adjusted Close, plus a few macro columns
# we ignore. The dataset is close-only (no OHLC); for close-to-close
# strategies on daily bars that is sufficient.
US_MARKET_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)

# Federal Reserve daily H.10 exchange rates (foreign currency per USD) for
# every major reserve currency, 1971 to present. Long tidy frame with
# columns: Date, Country, Exchange rate.
FED_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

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


def fetch_spx() -> pd.DataFrame:
    """Daily S&P 500 close prices from SteelCerberus/us-market-data.

    Returns a bars-shaped DataFrame (ts, open, high, low, close, volume).
    Source is close-only; OHL columns are synthesized = close, volume = 0.
    """
    cache = CACHE_DIR / "SPX.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(US_MARKET_URL)
        df = pd.read_csv(io.BytesIO(raw))
        # The dataset's "Adjusted Close" is a total-return index; we want
        # the price index so factor-based mean-reversion / momentum stays
        # cleanly comparable to SPY price moves.
        if "Close" not in df.columns:
            raise RuntimeError("US market dataset is missing the 'Close' column")
        df = df[["Date", "Close"]].dropna()
        df.columns = ["ts", "close"]
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]]
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily Federal Reserve H.10 foreign-currency-per-USD rate for ``country``.

    ``country`` is the Fed's country label (e.g. ``"Euro"``, ``"Japan"``,
    ``"United Kingdom"``, ``"Switzerland"``, ``"Canada"``, ``"Australia"``).
    Returns bars-shaped (ts/OHLCV). Source is close-only; OHL = close.

    Semantic note: the Fed reports rates as foreign units per 1 USD, so a
    rising series means USD is *appreciating* vs that currency. For a
    TSMOM-style strategy this changes the economic interpretation
    (rising "Euro" = bullish USD vs EUR) but not the statistical signal.
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FED_FX_URL)
        full = pd.read_csv(io.BytesIO(raw))
        full = full[full["Country"] == country].copy()
        if len(full) == 0:
            available = sorted(pd.read_csv(io.BytesIO(raw))["Country"].unique())
            raise RuntimeError(f"Country {country!r} not in Fed FX dataset. Available: {available}")
        full = full[["Date", "Exchange rate"]].dropna()
        full.columns = ["ts", "close"]
        full["ts"] = pd.to_datetime(full["ts"], utc=True)
        full["open"] = full["close"]
        full["high"] = full["close"]
        full["low"] = full["close"]
        full["volume"] = 0.0
        full = full[["ts", "open", "high", "low", "close", "volume"]]
        full = full.sort_values("ts").reset_index(drop=True)
        df = full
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
