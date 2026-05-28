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
  - ``datasets/exchange-rates`` (PDDL licence) for daily Federal Reserve
    H.10 spot foreign-exchange rates (quoted as foreign currency per USD).
    Long history: 1971-present for the majors.
  - ``SteelCerberus/us-market-data`` (MIT licence) for a long-history US
    equity total-return series since 1885 (a reconstructed S&P composite
    proxy with dividends added — close to a SPY total-return time series
    for any modern subset).

SPY / AAPL daily OHLC could not be fetched as branded tickers within the
sandbox; the US-market-data set above is the closest available proxy.
This constraint is recorded under ``research/meta/``.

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
US_MARKET_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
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
        df["ts"] = pd.to_datetime(df["date"], format="%m/%d/%Y", utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Fetch Federal Reserve H.10 daily spot exchange rate (foreign / USD).

    Args:
        country: country name as it appears in the datasets/exchange-rates
            CSV. Examples: ``"Euro"``, ``"United Kingdom"``, ``"Japan"``,
            ``"Australia"``, ``"New Zealand"``, ``"Canada"``,
            ``"Switzerland"``.

    Returns a daily OHLC frame with close = the spot rate. Open/high/low
    are set equal to close — this is a single-print daily H.10 series
    with no intraday detail. Used only for close-to-close strategies.

    The cache file name slugifies the country name to lowercase with
    underscores: ``"New Zealand" -> "fx_new_zealand.parquet"``.
    """
    slug = country.lower().replace(" ", "_")
    cache = CACHE_DIR / f"fx_{slug}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        wide = pd.read_csv(io.BytesIO(raw))
        wide.columns = [c.strip() for c in wide.columns]
        if not {"Date", "Country", "Exchange rate"}.issubset(wide.columns):
            raise RuntimeError(f"unexpected columns in exchange-rates CSV: {list(wide.columns)}")
        sub = wide[wide["Country"] == country].copy()
        if sub.empty:
            raise RuntimeError(f"no rows for country={country!r} in exchange-rates CSV")
        sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
        sub = sub.rename(columns={"Exchange rate": "close"})
        sub["close"] = pd.to_numeric(sub["close"], errors="coerce")
        sub = sub.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
        sub["open"] = sub["close"]
        sub["high"] = sub["close"]
        sub["low"] = sub["close"]
        sub["volume"] = 0.0
        df = sub[["ts", "open", "high", "low", "close", "volume"]]
        df.to_parquet(cache)
    return df


def fetch_us_market() -> pd.DataFrame:
    """Long-history US equity total-return proxy (close-only) since 1885.

    Source: ``SteelCerberus/us-market-data`` — reconstructed S&P composite
    with dividends added (cf. the repo README). We use the ``Adjusted Close``
    column as the close field; OHLC is degenerate (close-only series).
    """
    cache = CACHE_DIR / "us_market.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(US_MARKET_URL)
        wide = pd.read_csv(io.BytesIO(raw))
        if not {"Date", "Adjusted Close"}.issubset(wide.columns):
            raise RuntimeError(f"unexpected columns: {list(wide.columns)}")
        df = pd.DataFrame(
            {
                "ts": pd.to_datetime(wide["Date"], utc=True),
                "close": pd.to_numeric(wide["Adjusted Close"], errors="coerce"),
            }
        ).dropna()
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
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
