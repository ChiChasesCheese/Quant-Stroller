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
WTI_URL = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv"

UA = {"User-Agent": "Mozilla/5.0"}

# Fed H.10 country labels → standard 3-letter currency code (ISO 4217).
# All H.10 fixings are quoted as "foreign currency per USD" so a long-FCY
# position's value in USD equals 1 / H10_rate; we invert downstream.
FX_COUNTRY_TO_CCY = {
    "Euro": "EUR",
    "Japan": "JPY",
    "United Kingdom": "GBP",
    "Australia": "AUD",
    "Canada": "CAD",
    "Switzerland": "CHF",
    "New Zealand": "NZD",
    "Norway": "NOK",
    "Sweden": "SEK",
    "Singapore": "SGD",
    "Denmark": "DKK",
    "Hong Kong": "HKD",
    "South Korea": "KRW",
    "China": "CNY",
    "Mexico": "MXN",
    "Brazil": "BRL",
    "South Africa": "ZAR",
    "India": "INR",
}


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


def fetch_fx_panel(currencies: list[str] | None = None) -> pd.DataFrame:
    """Daily FX rates from the Fed H.10 release (mirrored on GitHub).

    The source file ``datasets/exchange-rates`` reports rates as
    *foreign currency per USD*. For trading-side semantics we want the
    opposite — *USD per foreign currency*, so a long-FCY position's
    daily PnL is ``+price.pct_change()``. The function inverts the
    rate before returning.

    Returns:
        Wide DataFrame indexed by tz-aware UTC date, columns are 3-letter
        currency codes (e.g. EUR, JPY). NaN where the H.10 release did
        not publish (US bank holidays, foreign-only holidays).
    """
    cache = CACHE_DIR / "fx_panel.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL, timeout=60.0)
        df = pd.read_csv(io.BytesIO(raw))
        df["Date"] = pd.to_datetime(df["Date"], utc=True)
        df["ccy"] = df["Country"].map(FX_COUNTRY_TO_CCY)
        df = df.dropna(subset=["ccy"])
        df = df[["Date", "ccy", "Exchange rate"]].rename(
            columns={"Date": "ts", "Exchange rate": "rate"}
        )
        wide = df.pivot(index="ts", columns="ccy", values="rate").sort_index()
        # Invert: H.10 quotes FCY/USD; we want USD/FCY (price of 1 FCY in USD).
        wide = 1.0 / wide
        wide.to_parquet(cache)
        df = wide

    if currencies is not None:
        keep = [c for c in currencies if c in df.columns]
        df = df[keep]
    return df


def fetch_wti() -> pd.DataFrame:
    """Daily WTI crude OHLC (close-only synthesized OHLC) from datasets/oil-prices."""
    cache = CACHE_DIR / "WTI.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(WTI_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "price"]].rename(columns={"price": "close"}).dropna()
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
