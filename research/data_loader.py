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
  - ``datasets/exchange-rates`` (PDDL licence) for daily reference FX
    rates against USD, 22 currencies, 1971→present. The csv is
    long-form (Date, Country, "Exchange rate"), one quote per
    currency per day in USD-quoted convention (e.g. Euro = USD/EUR for
    most years).
  - ``willhjw/big_movers`` for SPY daily OHLC 2000→2025.
  - ``FarhanAli97`` mirrors of yfinance pulls (AAPL/MSFT/TSLA daily
    OHLC, 1980/1986/2010→Nov 2024). Format: tz-aware datetimes.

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
        df["ts"] = pd.to_datetime(df["date"], format="ISO8601", utc=True)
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


# ---------- Equity OHLC from public GitHub mirrors ----------

_EQUITY_URLS = {
    "AAPL": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
        "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
    ),
    "MSFT": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024/main/"
        "Microsoft%20(MSFT)%20From%201986%20To%20Dec-2024.csv"
    ),
    "TSLA": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Tesla-TSLA-Stock-Data-2010-to-December-2024/main/"
        "Tesla%20(TSLA)%20From%202010%20To%20Dec-2024.csv"
    ),
    "SPY": (
        "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
    ),
}


def fetch_equity(symbol: str) -> pd.DataFrame:
    """Daily OHLC for a US equity ticker. Returns ts (UTC) + OHLCV.

    The FarhanAli97 mirrors give tz-aware ISO dates with NY offsets; we
    re-anchor to UTC at midnight to be consistent with the rest of the
    repo's UTC discipline (the original NY-close time is preserved when
    converted to UTC, so two adjacent days remain at exactly 24h apart).
    """
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
        return df
    if symbol not in _EQUITY_URLS:
        raise KeyError(f"no public mirror configured for {symbol}")
    raw = _http_get(_EQUITY_URLS[symbol])
    df = pd.read_csv(io.BytesIO(raw))

    if symbol == "SPY":
        # willhjw/big_movers: MM/DD/YYYY ascending-then-descending, no guarantee
        df["ts"] = pd.to_datetime(df["DateTime"], format="%m/%d/%Y", utc=True)
        df = df.rename(
            columns={
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume",
            }
        )
    else:
        # FarhanAli97 mirrors: "2024-11-29 00:00:00-05:00" -- tz-aware ISO
        ts = pd.to_datetime(df["Date"], utc=True)
        # Normalize to midnight UTC so equity bars align with FX/crypto
        # which are quoted at 00:00 UTC. (The local NY-close vs midnight
        # offset is just a tagging convention; close-to-close P&L is
        # invariant under it.)
        df["ts"] = ts.dt.normalize()
        df = df.rename(
            columns={
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume",
            }
        )

    df = (
        df[["ts", "open", "high", "low", "close", "volume"]]
        .dropna(subset=["close"])
        .sort_values("ts")
        .drop_duplicates(subset=["ts"], keep="last")
        .reset_index(drop=True)
    )
    df.to_parquet(cache)
    return df


# ---------- FX from datasets/exchange-rates ----------

FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

# Country name → FX-pair convention. Most rates are quoted as foreign-per-USD
# (so rising series = stronger USD, weaker foreign). The dataset comment we
# verified shows EUR=0.91 ~ 1 USD = 0.91 EUR (USD/EUR), JPY=141 ~ 1 USD = 141
# JPY (USD/JPY). To trade "long EUR", we'd hold 1/EUR_rate USD-equivalent.
# For mean-reversion (our use case) the direction of the rate doesn't matter
# because the spread is invariant under inversion up to a sign — but we
# document the convention here for downstream readers.
FX_COUNTRIES = {
    "EUR": "Euro",
    "JPY": "Japan",
    "GBP": "United Kingdom",
    "CHF": "Switzerland",
    "CAD": "Canada",
    "AUD": "Australia",
    "NZD": "New Zealand",
    "SEK": "Sweden",
    "NOK": "Norway",
    "DKK": "Denmark",
}


def fetch_fx_wide(start: str | None = None) -> pd.DataFrame:
    """All FX series, wide (ts by ccy). Index is UTC date."""
    cache = CACHE_DIR / "fx_wide.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        long = pd.read_csv(io.BytesIO(raw))
        long["ts"] = pd.to_datetime(long["Date"], utc=True)
        long = long.rename(columns={"Exchange rate": "rate"})

        invert = {v: k for k, v in FX_COUNTRIES.items()}
        long = long[long["Country"].isin(invert.keys())].copy()
        long["ccy"] = long["Country"].map(invert)
        df = long.pivot(index="ts", columns="ccy", values="rate")
        df = df.sort_index().ffill()  # the source already has weekends as NaN
        df.to_parquet(cache)
    if start is not None:
        df = df[df.index >= pd.Timestamp(start, tz="UTC")]
    return df


def fx_to_bars(fx_wide: pd.DataFrame, ccy: str) -> pd.DataFrame:
    """Extract one FX series into bars format. ccy is the 3-letter code."""
    s = fx_wide[ccy].dropna()
    df = pd.DataFrame(
        {
            "ts": s.index,
            "open": s.values,
            "high": s.values,
            "low": s.values,
            "close": s.values,
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    return df
