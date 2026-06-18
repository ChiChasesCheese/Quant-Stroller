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
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
WTI_URL = "https://raw.githubusercontent.com/datasets/oil-prices/master/data/wti-daily.csv"
BRENT_URL = "https://raw.githubusercontent.com/datasets/oil-prices/master/data/brent-daily.csv"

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


def fetch_spy() -> pd.DataFrame:
    """Daily SPY OHLC from willhjw/big_movers (MIT-licensed mirror).

    The upstream file is in reverse-chronological order with ``MM/DD/YYYY``
    dates and a ``DateTime`` column header — we normalise both."""
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPY_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["DateTime"], format="%m/%d/%Y", utc=True)
        df = df[["ts", "Open", "High", "Low", "Close", "Volume"]].copy()
        df.columns = ["ts", "open", "high", "low", "close", "volume"]
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily Fed H.10 exchange rate for one country, returned as OHLC bars.

    The source dataset has one ``Date,Country,Exchange rate`` row per
    (date, country); we filter to ``country`` and synthesise OHLC = close
    (the H.10 series is a single noon-fixing rate per day, no intraday
    OHLC structure). Forward-fill across weekends and US holidays is
    explicitly NOT done — gap days are dropped, so the resulting frame is
    a pure trading-day series. Available countries (per the upstream file):
    Australia, Brazil, Canada, China, Denmark, Euro, Hong Kong, India,
    Japan, Malaysia, Mexico, New Zealand, Norway, Singapore, South Africa,
    South Korea, Sweden, Switzerland, Taiwan, Thailand, United Kingdom,
    Venezuela.

    NOTE on rate convention: the Fed H.10 file follows the publication's
    own convention — some currencies are quoted as USD-per-unit-of-FCU
    (Australia, Euro, UK, New Zealand) and others as FCU-per-USD (Japan,
    Switzerland, Canada, etc.). For pairs trading we use *log-prices*
    inside a single column, so the convention only affects the sign of
    β between two columns. The cointegration relationship is unaffected.
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df = df[df["Country"] == country].copy()
    if df.empty:
        raise RuntimeError(f"no rows for country={country!r} in {FX_URL}")
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df = df[["ts", "Exchange rate"]].copy()
    df.columns = ["ts", "close"]
    df = df.dropna(subset=["close"])
    # H.10 occasionally reports a literal blank / "ND" for holidays; cast.
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"])
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_oil(grade: str) -> pd.DataFrame:
    """Daily WTI or Brent crude OHLC from datasets/oil-prices (PDDL).

    ``grade`` is ``"wti"`` or ``"brent"``. Source is a single ``Date,Price``
    column; we synthesise OHLC = close (daily settlement price, no
    intra-day OHLC published in this public mirror).
    """
    grade = grade.lower()
    if grade not in ("wti", "brent"):
        raise ValueError(f"grade must be 'wti' or 'brent', got {grade!r}")
    url = WTI_URL if grade == "wti" else BRENT_URL
    cache = CACHE_DIR / f"OIL_{grade}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df = df[["ts", "Price"]].copy()
    df.columns = ["ts", "close"]
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"])
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def align_pair(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """Inner-join two bar frames on ``ts``, returning a wide close panel.

    Output columns: the two passed frames' ``close`` series, indexed on the
    intersection of trading days.  Used by pair-trading research scripts.
    """
    aa = a[["ts", "close"]].rename(columns={"close": "A"})
    bb = b[["ts", "close"]].rename(columns={"close": "B"})
    merged = aa.merge(bb, on="ts", how="inner").sort_values("ts").reset_index(drop=True)
    return merged


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
