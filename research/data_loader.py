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
        # Upstream switched from "%m/%d/%Y" to ISO "%Y-%m-%d" between rounds.
        # Use the format-agnostic parser; both forms round-trip cleanly.
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


_FX_COUNTRIES: dict[str, str] = {
    # Map our short code → the "Country" column name in the upstream CSV.
    # The series value is "foreign currency per USD" — a *strengthening USD*
    # means the series rises. For a USD-perspective momentum strategy on
    # this panel, "long the series" = long USD vs that currency.
    "EUR": "Euro",
    "JPY": "Japan",
    "GBP": "United Kingdom",
    "CHF": "Switzerland",
    "AUD": "Australia",
    "CAD": "Canada",
    "NZD": "New Zealand",
    "NOK": "Norway",
    "SEK": "Sweden",
    "CNY": "China",
    "SGD": "Singapore",
    "HKD": "Hong Kong",
    "INR": "India",
    "KRW": "South Korea",
    "MXN": "Mexico",
    "ZAR": "South Africa",
}


def _load_fx_full() -> pd.DataFrame:
    """One-shot load of the entire FX CSV; cached on disk as parquet."""
    cache = CACHE_DIR / "fx_daily.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df = df.rename(columns={"Country": "country", "Exchange rate": "rate"})
    df = df[["ts", "country", "rate"]].sort_values(["country", "ts"]).reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(code: str) -> pd.DataFrame:
    """Fetch one FX series in OHLC form. Single-rate per day; OHLC = close
    (the upstream CSV is daily reference rates only, no intraday)."""
    if code not in _FX_COUNTRIES:
        raise ValueError(f"unknown FX code {code!r}; supported: {sorted(_FX_COUNTRIES)}")
    cache = CACHE_DIR / f"FX_{code}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    full = _load_fx_full()
    country = _FX_COUNTRIES[code]
    sub = full[full["country"] == country].copy()
    if sub.empty:
        raise RuntimeError(f"no rows for {code} ({country}) in FX CSV")
    # Drop holiday NaNs at the country level. The upstream CSV emits a NaN
    # row when a market is closed; that's not useful for a close-only series.
    sub = sub.dropna(subset=["rate"])
    rates = sub["rate"].astype(float).to_numpy()
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(sub["ts"], utc=True).to_numpy(),
            "open": rates,
            "high": rates,
            "low": rates,
            "close": rates,
            "volume": 0.0,
        }
    )
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


_PY4FI_URL = (
    "https://raw.githubusercontent.com/yhilpisch/py4fi2nd/master/source/tr_eikon_eod_data.csv"
)


def _load_py4fi_full() -> pd.DataFrame:
    """One-shot load + cache of the py4fi end-of-day data set.

    Covers 2010-01-01 to 2018-06-29, daily close-only for: AAPL.O, MSFT.O,
    INTC.O, AMZN.O, GS.N, SPY, .SPX, .VIX, EUR=, XAU=, GDX, GLD. Reasonably
    clean — a few leading NaN rows the user must ffill if they want a
    contiguous panel.
    """
    cache = CACHE_DIR / "py4fi_eod.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(_PY4FI_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df = df.drop(columns=["Date"]).sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_us_equity(ticker: str) -> pd.DataFrame:
    """Fetch a single US-equity series in OHLC form. py4fi2nd is close-only,
    so OHLC = close. Tickers: AAPL, MSFT, INTC, AMZN, GS, SPY, GLD, GDX."""
    aliases = {
        "AAPL": "AAPL.O",
        "MSFT": "MSFT.O",
        "INTC": "INTC.O",
        "AMZN": "AMZN.O",
        "GS": "GS.N",
        "SPY": "SPY",
        "GLD": "GLD",
        "GDX": "GDX",
    }
    if ticker not in aliases:
        raise ValueError(f"unknown US equity ticker {ticker!r}; supported: {sorted(aliases)}")
    cache = CACHE_DIR / f"US_{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    full = _load_py4fi_full()
    col = aliases[ticker]
    sub = full[["ts", col]].dropna()
    if sub.empty:
        raise RuntimeError(f"no rows for {ticker} ({col})")
    rates = sub[col].astype(float).to_numpy()
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(sub["ts"], utc=True).to_numpy(),
            "open": rates,
            "high": rates,
            "low": rates,
            "close": rates,
            "volume": 0.0,
        }
    )
    out = out.sort_values("ts").reset_index(drop=True)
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
