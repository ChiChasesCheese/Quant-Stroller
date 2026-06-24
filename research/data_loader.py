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

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    """Robust GET for the agent proxy: urllib can short-read on large
    files behind the proxy (observed on the 6+MB FX CSV), so fall back
    to curl when urllib raises IncompleteRead.
    """
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return bytes(r.read())
    except Exception:
        import subprocess

        out = subprocess.run(
            ["curl", "-sSL", "--max-time", str(int(timeout)), url],
            check=True,
            capture_output=True,
        )
        return out.stdout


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
        df["ts"] = pd.to_datetime(df["date"], utc=True, format="ISO8601")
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


# ----------------------------------------------------------------------
# Sources added for VRP research (S&P 500 OHLCV + FX close-to-USD).
# ----------------------------------------------------------------------

SP500_URL = "https://raw.githubusercontent.com/vijinho/sp500/master/csv/sp500.csv"
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"


def fetch_sp500() -> pd.DataFrame:
    """vijinho/sp500 daily OHLCV, 1950-01-03 to 2018-12-21."""
    cache = CACHE_DIR / "SP500.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SP500_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df = df.rename(
            columns={
                "Date": "ts",
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume",
            }
        )
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df = df[["ts", "open", "high", "low", "close", "volume"]]
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Single-currency vs-USD daily close from datasets/exchange-rates.

    The dataset is published as *quote-currency-per-USD*. For "Euro" the
    column is EUR per USD, which is the inverse of the conventional
    EUR/USD quote. The series is returned as-is; callers convert.

    Args:
        country: dataset country code, e.g. "Euro", "United Kingdom",
            "Japan", "Switzerland", "Canada", "Australia".
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        full = pd.read_csv(io.BytesIO(raw))
        df = full[full["Country"] == country].copy()
        if df.empty:
            raise RuntimeError(
                f"No FX rows for country={country!r} in {FX_URL}; "
                "inspect CSV header for valid names."
            )
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df["close"] = df["Exchange rate"].astype(float)
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]]
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def merge_with_vix(
    underlying: pd.DataFrame,
    vix: pd.DataFrame,
) -> pd.DataFrame:
    """Inner-join VIX close onto an underlying bars frame on the ts column.

    Inner join because the dual-calendar intersection (NYSE + CBOE) is
    the only set of dates where both legs of the VRP exist. Outer-joining
    would silently insert NaN VIX on equity-only dates and contaminate
    the realized-variance window.
    """
    u = underlying.copy()
    v = vix[["ts", "close"]].rename(columns={"close": "vix_close"})
    merged = u.merge(v, on="ts", how="inner")
    return merged.sort_values("ts").reset_index(drop=True)
