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
SP500_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
HACKINGTHEMARKETS_SPY_URL = (
    "https://raw.githubusercontent.com/hackingthemarkets/datasets/master/spy.csv"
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
    """Daily USD-vs-foreign-currency rate from the FRED H.10 release, hosted in
    ``datasets/exchange-rates``. Values are units of foreign currency per
    1 USD (so a rising series means USD strength).

    ``country`` must be one of the H.10 country names: ``"Euro"``,
    ``"Japan"``, ``"United Kingdom"``, ``"Switzerland"``, ``"Canada"``,
    ``"Australia"``, ``"New Zealand"``, ``"Sweden"``, ``"Norway"``,
    ``"Singapore"``, etc.

    The dataset has only a single daily mid-rate (no OHLC). The
    strategy backtests use close-to-close returns, so OHLC == close is
    a clean approximation. Holidays produce gaps (we forward-fill in
    the caller, after aligning indices).
    """
    safe = country.replace(" ", "_")
    cache = CACHE_DIR / f"FX_{safe}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        df_all = pd.read_csv(io.BytesIO(raw))
        # Some country names are formatted with a leading space in the CSV.
        df_all["Country"] = df_all["Country"].astype(str).str.strip()
        df = df_all[df_all["Country"] == country].copy()
        if df.empty:
            raise RuntimeError(f"country {country!r} not present in exchange-rates CSV")
        df["ts"] = pd.to_datetime(df["Date"], utc=True, errors="coerce")
        df = df.dropna(subset=["ts", "Exchange rate"])
        df = df.rename(columns={"Exchange rate": "close"})
        df["close"] = df["close"].astype(float)
        df["open"] = df["close"]
        df["high"] = df["close"]
        df["low"] = df["close"]
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_sp500() -> pd.DataFrame:
    """Daily S&P 500 close (with risk-free-rate column) from SteelCerberus
    /us-market-data. The "Adjusted Close" column reinvests dividends — we
    use it as the SPY-equivalent total-return series. No OHLC; close-only.

    Returns OHLC bars where ``close == adjusted_close`` (total return
    index). The unadjusted close is kept too, just in case.
    """
    cache = CACHE_DIR / "SP500.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SP500_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts", "Adjusted Close"])
    out = pd.DataFrame(
        {
            "ts": df["ts"],
            "open": df["Adjusted Close"].astype(float),
            "high": df["Adjusted Close"].astype(float),
            "low": df["Adjusted Close"].astype(float),
            "close": df["Adjusted Close"].astype(float),
            "volume": 0.0,
            "unadjusted_close": df["Close"].astype(float),
            "risk_free_rate": df["Risk Free Rate"].astype(float),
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
