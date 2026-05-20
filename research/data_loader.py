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
  - ``QuantConnect/Lean`` (Apache 2.0) bundles **SPY / QQQ / IWM / AAPL**
    daily OHLC from 1998-01-02 through 2021-03-31 as zipped CSVs at
    ``Data/equity/usa/daily/{symbol}.zip``. Prices stored as integer
    deci-cents (x 10000), volume in shares. Adjusted close not provided.
  - ``FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024`` (no
    explicit licence; public repo) — AAPL split/dividend-adjusted close
    1980-12-12 through 2024-11-29. Lets us extend AAPL beyond QC Lean's
    2021 cutoff to cover 2022 bear / 2023-2024 recovery regimes.
  - ``datasets/exchange-rates`` (PDDL) — US Federal Reserve H.10 daily
    spot FX rates through ~present. **Close-only** (no OHLC); usable
    for close-to-close strategies. Euro/UK quoted as USD-per-FX
    (inverse of usual EURUSD/GBPUSD convention).

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.
"""

from __future__ import annotations

import io
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
QC_LEAN_EQUITY_BASE = (
    "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/equity/usa/daily"
)
AAPL_EXTENDED_URL = (
    "https://raw.githubusercontent.com/FarhanAli97/"
    "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
    + urllib.parse.quote("Apple (AAPL) From 1980 To Dec-2024.csv")
)
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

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


def fetch_qc_equity(symbol: str) -> pd.DataFrame:
    """Fetch SPY / QQQ / IWM / AAPL daily OHLC from QuantConnect Lean.

    Coverage: 1998-01-02 → 2021-03-31 for SPY/AAPL; later starts for QQQ
    (1999-03-10) and IWM (2000-05-26). Prices in the source are integer
    deci-cents (x 10000); we convert to dollars.
    """
    sym = symbol.lower()
    cache = CACHE_DIR / f"qc_{sym}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{QC_LEAN_EQUITY_BASE}/{sym}.zip"
    raw = _http_get(url, timeout=60.0)
    zf = zipfile.ZipFile(io.BytesIO(raw))
    inner = zf.namelist()[0]
    with zf.open(inner) as f:
        df = pd.read_csv(f, header=None)
    df.columns = ["ts_raw", "open", "high", "low", "close", "volume"]
    # ts_raw is "YYYYMMDD 00:00"; date only is enough for daily bars.
    df["ts"] = pd.to_datetime(df["ts_raw"].str.slice(0, 8), format="%Y%m%d", utc=True)
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float) / 10_000.0
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_aapl_extended() -> pd.DataFrame:
    """Fetch AAPL daily OHLC (split/dividend-adjusted) through 2024-11-29.

    Source: FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024.
    Columns we read: Date, Open, High, Low, Close, Volume. The Close
    series is back-adjusted (1980 open ≈ $0.10, not the unadjusted ~$23),
    which is appropriate for any close-to-close return strategy.
    """
    cache = CACHE_DIR / "aapl_extended.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(AAPL_EXTENDED_URL, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    # Date includes a tz suffix like "2024-11-29 00:00:00-05:00"; parse with
    # utc=True to normalize.
    df["ts"] = pd.to_datetime(df["Date"], utc=True).dt.normalize()
    df = df.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.drop_duplicates(subset="ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Fetch a daily FX spot rate from datasets/exchange-rates.

    ``country`` must be one of the H.10 entries, e.g. ``"Euro"``,
    ``"Japan"``, ``"United Kingdom"``.

    The source provides **close only** (no OHLC). For our close-to-close
    seasonality strategy this is sufficient; the synthesized OHLC has
    open=high=low=close. Documented in research notes.

    Convention: H.10 quotes Euro and UK as USD-per-FX (e.g. 1.0850 USD
    per EUR), and Japan as JPY-per-USD (e.g. 149.5 JPY per USD). We keep
    the source's convention — close-to-close returns are convention-
    invariant in magnitude (only sign flips with inversion), which the
    TOM rule does not care about as long as we're consistent.
    """
    cache = CACHE_DIR / f"fx_{country.replace(' ', '_').lower()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df = df[df["Country"] == country].copy()
    if df.empty:
        raise RuntimeError(f"country '{country}' not in exchange-rates dataset")
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df["close"] = df["Exchange rate"].astype(float)
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.dropna(subset=["close"]).reset_index(drop=True)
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
