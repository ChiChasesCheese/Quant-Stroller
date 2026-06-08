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
  - ``datasets/exchange-rates`` (PDDL licence) for daily FX rates (1971+).
    Values are foreign-currency-per-USD (e.g. "Euro" 0.85 ≈ 1 USD = 0.85 EUR;
    invert for the conventional quote). See ``fetch_fx``.
  - ``dea980/ETF-risk-forcasting`` (MIT) snapshot of yfinance for
    SPY / QQQ / IWM / IAU 2018-01-02 → 2024-12-30. See ``fetch_etf``.

These files cover 2018→present for US ETFs and 1999→present for FX, which
is the 5-year horizon the task requires. AAPL / individual stocks still
unreachable; this constraint is recorded under research/meta/.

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
ETF_BASE = "https://raw.githubusercontent.com/dea980/ETF-risk-forcasting/main/data/raw"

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


FX_COUNTRY_TO_CODE = {
    "Euro": "EUR",
    "United Kingdom": "GBP",
    "Japan": "JPY",
    "Switzerland": "CHF",
    "Canada": "CAD",
    "Australia": "AUD",
}


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily FX from datasets/exchange-rates. Returns close-only OHLC bars.

    The underlying CSV stores foreign currency per USD (e.g. "Euro" row has
    value 0.85 → 1 USD = 0.85 EUR). We **invert** so the returned series is
    the conventional USD per foreign currency quote (EUR/USD ≈ 1.18). That
    matches the way FX trading P&L is conventionally reported — a strategy
    that "goes long EUR" earns when EUR/USD rises.

    Args:
        country: One of the keys in ``FX_COUNTRY_TO_CODE``.
    """
    if country not in FX_COUNTRY_TO_CODE:
        raise KeyError(f"unknown FX country {country!r}; have {list(FX_COUNTRY_TO_CODE)}")
    code = FX_COUNTRY_TO_CODE[country]
    cache = CACHE_DIR / f"FX_{code}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        big = pd.read_csv(io.BytesIO(raw))
        big.columns = [c.strip() for c in big.columns]
        sub = big[big["Country"] == country].copy()
        if sub.empty:
            raise RuntimeError(f"no rows for {country!r} in FX CSV")
        sub["ts"] = pd.to_datetime(sub["Date"], utc=True, errors="coerce")
        sub = sub.dropna(subset=["ts", "Exchange rate"])
        # invert: foreign per USD → USD per foreign (conventional quote)
        rate = pd.to_numeric(sub["Exchange rate"], errors="coerce")
        sub = sub[rate > 0].copy()
        usd_per_fx = 1.0 / pd.to_numeric(sub["Exchange rate"], errors="coerce")
        df = pd.DataFrame(
            {
                "ts": sub["ts"].values,
                "open": usd_per_fx.values,
                "high": usd_per_fx.values,
                "low": usd_per_fx.values,
                "close": usd_per_fx.values,
                "volume": 0.0,
            }
        )
        df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
        df.to_parquet(cache)
    if df["ts"].dt.tz is None:
        df["ts"] = df["ts"].dt.tz_localize("UTC")
    return df


def fetch_etf(symbol: str) -> pd.DataFrame:
    """Daily ETF OHLC pulled from a redistributable yfinance snapshot.

    Supported tickers (2018-01-02 → 2024-12-30): SPY, QQQ, IWM, IAU.
    The upstream CSV is a yfinance dump with three header rows
    (``Price / Ticker / Date`` then data) which we skip.

    Note: Close values are split-and-dividend adjusted at the upstream
    fetch time; this is fine for total-return strategies, slightly
    inaccurate for nominal-price strategies. Mean-reversion / breakout
    work on adjusted prices.
    """
    supported = {"SPY", "QQQ", "IWM", "IAU"}
    if symbol.upper() not in supported:
        raise KeyError(f"unsupported ETF {symbol!r}; have {sorted(supported)}")
    sym = symbol.upper()
    cache = CACHE_DIR / f"ETF_{sym}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        url = f"{ETF_BASE}/{sym}_2018-01-01_2024-12-31.csv"
        raw = _http_get(url)
        # File layout: first 3 lines are headers (Price/Ticker/Date) then data.
        df = pd.read_csv(io.BytesIO(raw), skiprows=3, header=None)
        df.columns = ["ts", "close", "high", "low", "open", "volume"]
        df["ts"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
        df = df.dropna(subset=["ts"])
        df = df[["ts", "open", "high", "low", "close", "volume"]]
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    # Ensure UTC tz survives the parquet roundtrip.
    if df["ts"].dt.tz is None:
        df["ts"] = df["ts"].dt.tz_localize("UTC")
    return df


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
