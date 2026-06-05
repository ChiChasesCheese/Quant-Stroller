"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
Sources that work from inside this allowlist (verified 2026-06-05):

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) for the Fed H.10 daily
    non-broad index foreign exchange rates: Euro, U.K., Japan, Switzerland,
    Canada, Australia, etc. Spot close only — we synthesize OHLC = close.
  - ``FarhanAli97/<ticker>-Stock-Data-...`` (CC0 / public) for US single-
    name equity daily OHLC. Covers AAPL, MSFT, INTC, NVDA, AMZN, TSLA,
    ADBE, META, with full OHLC + Volume going back to each stock's IPO.

These together cover 2018-2024 with both traditional-market equities
(US single names + FX) and crypto, satisfying the traditional-anchor
discipline in the agent task.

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
# US equity single-name OHLC (FarhanAli97 mirrors of Yahoo data)
# ---------------------------------------------------------------------------

# Mapping: ticker -> (repo path, csv filename). The filenames embed spaces
# and parens, so we URL-encode in the fetch function.
_STOCK_REPOS: dict[str, tuple[str, str]] = {
    "AAPL": (
        "Apple-AAPL-Stock-Data-1980-to-December-2024",
        "Apple (AAPL) From 1980 To Dec-2024.csv",
    ),
    "MSFT": (
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024",
        "Microsoft (MSFT) From 1986 To Dec-2024.csv",
    ),
    "INTC": (
        "Intel-INTC-Stock-Data-1971-to-December-2024",
        "Intel (INTC) From 1971 To Dec-2024.csv",
    ),
    "NVDA": (
        "NVIDIA-NVDA-Stock-Data-1999-to-December-2024",
        "NVIDIA (NVDA) From 1999 To Dec-2024.csv",
    ),
    "AMZN": (
        "Amazon-AMZN-Stock-Data-1997-to-December-2024",
        "Amazon (AMZN) From 1997 To Dec-2024.csv",
    ),
    "TSLA": (
        "Tesla-TSLA-Stock-Data-2010-to-December-2024",
        "Tesla (TSLA) From 2010 To Dec-2024.csv",
    ),
    "ADBE": (
        "Adobe-ADBE-Stock-Data-1986-to-December-2024",
        "Adobe (ADBE) From 1986 To Dec-2024.csv",
    ),
    "META": (
        "Meta-Platforms-META-Stock-Data-2012-to-December-2024",
        "META From 2012 To Dec-2024.csv",
    ),
}

_STOCK_BASE = "https://raw.githubusercontent.com/FarhanAli97"


def fetch_stock(ticker: str) -> pd.DataFrame:
    """Fetch a US-listed single-name daily OHLC series from the FarhanAli97
    repository family. Returns standard ``[ts, open, high, low, close, volume]``
    columns, ts UTC-tz-aware, sorted ascending.

    Available tickers: AAPL, MSFT, INTC, NVDA, AMZN, TSLA, ADBE, META.
    The upstream files end Nov-2024 — they are static snapshots, not live.
    """
    ticker = ticker.upper()
    if ticker not in _STOCK_REPOS:
        raise KeyError(f"unknown ticker {ticker!r}; available: {sorted(_STOCK_REPOS)}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    import urllib.parse as up

    repo, fname = _STOCK_REPOS[ticker]
    url = f"{_STOCK_BASE}/{repo}/main/{up.quote(fname)}"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # Yahoo-style schema: Date, Open, High, Low, Close, Volume
    df.columns = [c.strip().lower() for c in df.columns]
    if "adj close" in df.columns and "close" in df.columns:
        # Prefer adjusted close so splits/dividends are accounted for. The
        # FarhanAli97 mirrors already contain split-adjusted prices in
        # 'close', but if 'adj close' is present we use it.
        df["close"] = df["adj close"]
    df["ts"] = pd.to_datetime(df["date"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts", "close"])
    # Some columns may be missing — fall back to close for open/high/low.
    for col in ("open", "high", "low"):
        if col not in df.columns:
            df[col] = df["close"]
    if "volume" not in df.columns:
        df["volume"] = 0.0
    out = (
        df[["ts", "open", "high", "low", "close", "volume"]]
        .astype({"open": float, "high": float, "low": float, "close": float, "volume": float})
        .sort_values("ts")
        .reset_index(drop=True)
    )
    out.to_parquet(cache)
    return out


# ---------------------------------------------------------------------------
# FX daily spot from the Fed H.10 release (via datasets/exchange-rates)
# ---------------------------------------------------------------------------

_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# Country labels in the upstream CSV. We expose convenient aliases too.
_FX_COUNTRIES: dict[str, str] = {
    "EUR": "Euro",
    "GBP": "United Kingdom",
    "JPY": "Japan",
    "CHF": "Switzerland",
    "CAD": "Canada",
    "AUD": "Australia",
}


def fetch_fed_fx(currency: str) -> pd.DataFrame:
    """Daily exchange rate vs USD from the Fed H.10 / datasets/exchange-rates.

    Returns daily close-only OHLC bars in the canonical schema. The
    upstream rate is quoted as "foreign currency units per USD" for every
    listed series — i.e. an *up* number means the foreign currency
    weakened vs USD. For the strategy this convention is irrelevant
    because spread-trades are sign-of-z driven, not direction.

    Available aliases: EUR (Euro), GBP (United Kingdom), JPY (Japan),
    CHF (Switzerland), CAD (Canada), AUD (Australia).
    """
    currency = currency.upper()
    if currency not in _FX_COUNTRIES:
        raise KeyError(f"unknown FX alias {currency!r}; available: {sorted(_FX_COUNTRIES)}")
    cache = CACHE_DIR / f"FX_{currency}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    # Cache the *entire* daily.csv after the first download to avoid pulling
    # the 30 MB file once per currency.
    raw_cache = CACHE_DIR / "_fed_fx_daily.parquet"
    if raw_cache.exists():
        raw_df = pd.read_parquet(raw_cache)
    else:
        raw = _http_get(_FX_URL)
        raw_df = pd.read_csv(io.BytesIO(raw))
        raw_df.to_parquet(raw_cache)

    country = _FX_COUNTRIES[currency]
    sub = raw_df[raw_df["Country"] == country].copy()
    if sub.empty:
        raise RuntimeError(f"no rows for {country!r} in upstream Fed FX data")
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True, errors="coerce")
    sub = sub.dropna(subset=["ts"])
    sub = sub.rename(columns={"Exchange rate": "close"})
    sub["close"] = pd.to_numeric(sub["close"], errors="coerce")
    sub = sub.dropna(subset=["close"])
    # Many holiday dates appear as NaN-equivalent; just drop them.
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = (
        sub[["ts", "open", "high", "low", "close", "volume"]]
        .sort_values("ts")
        .reset_index(drop=True)
    )
    out.to_parquet(cache)
    return out
