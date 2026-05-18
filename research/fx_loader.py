"""FX daily-rate fetcher from the FRED-mirrored github raw dataset.

The sandbox running this agent has no outbound network access except to
``raw.githubusercontent.com``. The ``datasets/exchange-rates`` repo
(MIT licence, derived from FRED H.10) mirrors daily reference rates for
22 currencies vs USD from 1971 through the present. Source URL:

    https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv

Each row is ``Date,Country,Exchange rate`` where the rate is quoted
**foreign currency per 1 USD** (so a rise in the number means USD
strengthening against that currency). All values were sanity-checked
against known historical levels for Jan 2019.

Cached as ``research/data/FX_<country>.parquet`` for re-use across
strategy validations. Delete a parquet to force a re-pull.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

FRED_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

_UA = {"User-Agent": "Mozilla/5.0"}

# Map shortname -> Country name in the upstream CSV. Slash convention is
# CCY/USD (i.e., the upstream rate is units of CCY per 1 USD, so a value
# of 109.22 for "Japan" means 109.22 JPY per 1 USD).
COUNTRY_BY_TICKER = {
    "EUR_USD": "Euro",
    "GBP_USD": "United Kingdom",
    "JPY_USD": "Japan",
    "AUD_USD": "Australia",
    "NZD_USD": "New Zealand",
    "CAD_USD": "Canada",
    "CHF_USD": "Switzerland",
    "SEK_USD": "Sweden",
    "NOK_USD": "Norway",
    "DKK_USD": "Denmark",
    "SGD_USD": "Singapore",
    "HKD_USD": "Hong Kong",
}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def _load_full_table() -> pd.DataFrame:
    """Load (and cache) the entire FRED daily FX table once."""
    cache = CACHE_DIR / "FRED_fx_daily.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FRED_FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df = df.rename(columns={"Date": "ts", "Exchange rate": "rate"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["rate"] = pd.to_numeric(df["rate"], errors="coerce")
    df = df.dropna(subset=["rate"])
    df = df.sort_values(["Country", "ts"]).reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(ticker: str) -> pd.DataFrame:
    """Fetch a daily FX series. Returns a bars-style DataFrame.

    Args:
        ticker: a key from ``COUNTRY_BY_TICKER`` (e.g. ``"EUR_USD"``).
            Note the quote convention is ``CCY per 1 USD`` for all
            series in the FRED dataset, so the underscore is just a
            label separator -- a high ``EUR_USD`` number means USD is
            *strong* against EUR.

    Returns:
        DataFrame with columns ``[ts, open, high, low, close, volume]``,
        sorted by ts ascending, ``ts`` is tz-aware UTC. We synthesize
        OHLC = close because the upstream series is reference-rate only
        (no intra-day OHLC). Volume is 0 (FX OTC, no central tape).
    """
    if ticker not in COUNTRY_BY_TICKER:
        raise KeyError(f"unknown FX ticker {ticker!r}; known = {sorted(COUNTRY_BY_TICKER)}")
    cache = CACHE_DIR / f"FX_{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    full = _load_full_table()
    country = COUNTRY_BY_TICKER[ticker]
    sub = full[full["Country"] == country].copy()
    sub = sub[["ts", "rate"]].rename(columns={"rate": "close"})
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    sub = sub[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
    sub.to_parquet(cache)
    return sub


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


def align_pair(
    a: pd.DataFrame,
    b: pd.DataFrame,
    name_a: str,
    name_b: str,
) -> pd.DataFrame:
    """Inner-join two bars frames on ``ts`` to produce a 2-column close panel.

    Different FRED series miss different days (Japan misses Japanese
    holidays; UK misses UK holidays; etc.). Inner join is the right
    behaviour: we can only trade days where both legs have a quote.
    """
    a2 = a[["ts", "close"]].rename(columns={"close": name_a})
    b2 = b[["ts", "close"]].rename(columns={"close": name_b})
    merged = pd.merge(a2, b2, on="ts", how="inner").sort_values("ts").reset_index(drop=True)
    merged = merged.set_index("ts")
    return merged
