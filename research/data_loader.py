"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist (each in its own loader function below):

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024`` for AAPL
    daily OHLC + volume from IPO 1980-12-12 through 2024-11-29.
  - ``SteelCerberus/us-market-data`` for a S&P-500 daily reconstruction
    (Close + Adjusted Close including reinvested dividends) running from
    1885-03 through 2025-12; close-only. Suitable for return-based
    strategies, NOT for any intra-bar (high/low) logic.
  - ``ejtraderLabs/historical-data`` for major FX daily OHLC running
    2012-12 through 2022-03 (EURUSD, USDJPY, GBPUSD).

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
AAPL_URL = (
    "https://raw.githubusercontent.com/FarhanAli97/"
    "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
    "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
)
SPX_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
FX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
FX_SCALE: dict[str, float] = {
    # Values stored as price * 10^N for tick precision. Inferred from the
    # raw values vs known historical levels (e.g. EURUSD ≈ 1.30 in 2012-12,
    # USDJPY ≈ 82, GBPUSD ≈ 1.61).
    "EURUSD": 1e5,
    "GBPUSD": 1e5,
    "USDJPY": 1e3,
}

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


def fetch_aapl() -> pd.DataFrame:
    """AAPL daily OHLC + volume, 1980-12-12 .. 2024-11-29 (UTC tz-aware)."""
    cache = CACHE_DIR / "AAPL.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(AAPL_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["ts"] = pd.to_datetime(df["Date"], utc=True).dt.normalize()
    df = df.rename(
        columns={"Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"}
    )
    out = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_spx() -> pd.DataFrame:
    """S&P-500 daily Close reconstruction (~1885-2025).

    Source has only Close / Adjusted Close (no high/low/open), so we synthesize
    OHLC = Adjusted Close. Suitable for any close-to-close strategy; not for
    intra-bar logic. Adjusted Close includes reinvested dividends.
    """
    cache = CACHE_DIR / "SPX.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True).dt.normalize()
    if "Adjusted Close" not in df.columns:
        raise RuntimeError("SPX source CSV missing 'Adjusted Close' column")
    close = df["Adjusted Close"].astype(float)
    out = pd.DataFrame({"ts": df["ts"], "open": close, "high": close, "low": close, "close": close})
    out["volume"] = 0.0
    out = out[["ts", "open", "high", "low", "close", "volume"]]
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX OHLC for one of EURUSD, GBPUSD, USDJPY (2012-12 .. 2022-03)."""
    pair = pair.upper()
    if pair not in FX_SCALE:
        raise ValueError(f"FX pair {pair!r} not supported (have {list(FX_SCALE)})")
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(f"{FX_BASE}/{pair}/{pair}d1.csv")
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True).dt.normalize()
    scale = FX_SCALE[pair]
    out = pd.DataFrame(
        {
            "ts": df["ts"],
            "open": df["open"].astype(float) / scale,
            "high": df["high"].astype(float) / scale,
            "low": df["low"].astype(float) / scale,
            "close": df["close"].astype(float) / scale,
            "volume": df.get("tick_volume", pd.Series(0.0, index=df.index)).astype(float),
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
