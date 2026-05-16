"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The redistributable, daily-resolution sources that work from inside this
allowlist:

  - ``coinmetrics/data`` (MIT) for crypto reference rates (BTC, ETH, ...).
    We pull ``PriceUSD`` and synthesize OHLC = close (close-to-close
    strategies are insensitive to intraday OHLC structure on daily bars).
  - ``datasets/finance-vix`` (PDDL) for the CBOE VIX daily OHLC.
  - ``QuantConnect/Lean/master/Data/equity/usa/daily/<ticker>.zip`` for
    US-listed ETF and large-cap daily OHLC. **This is the only equity
    OHLC source reachable through the sandbox** — coverage 1998-01 to
    2021-03 (when QuantConnect snapshotted the public sample). Tickers
    confirmed reachable: SPY, QQQ, IWM, AAPL, EEM (the others 404).
  - ``datasets/exchange-rates`` (FRED daily FX vs USD) for major currency
    pairs. Coverage 1971-01 to 2026-05. We expose EUR/USD, GBP/USD,
    JPY/USD, CAD/USD, CHF/USD, AUD/USD.

Files are cached under ``research/data/<symbol>.parquet``. Delete to refresh.
"""

from __future__ import annotations

import io
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
LEAN_EQUITY_BASE = (
    "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/equity/usa/daily"
)
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

UA = {"User-Agent": "Mozilla/5.0"}

# FRED daily FX series come as "<currency> per USD" for most, "USD per <currency>"
# for the original-quoting-convention countries. We always express as
# <BASE>/USD (1 unit of BASE in USD) so the price moves UP when BASE strengthens.
FX_COUNTRY_TO_BASE = {
    "Euro": ("EURUSD", "as-is"),  # FRED reports USD per EUR — already EUR/USD.
    "United Kingdom": ("GBPUSD", "as-is"),  # USD per GBP -> GBP/USD.
    "Japan": ("JPYUSD", "invert"),  # JPY per USD; we want JPY/USD.
    "Canada": ("CADUSD", "invert"),
    "Switzerland": ("CHFUSD", "invert"),
    "Australia": ("AUDUSD", "as-is"),  # USD per AUD -> AUD/USD.
}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def fetch_coin(symbol: str) -> pd.DataFrame:
    """Fetch a coinmetrics community-data CSV. Returns OHLC bars (daily, UTC)."""
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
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
        return pd.read_parquet(cache)
    raw = _http_get(VIX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], format="%m/%d/%Y", utc=True)
    df = df[["ts", "open", "high", "low", "close"]].copy()
    df["volume"] = 0.0
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_equity_lean(ticker: str) -> pd.DataFrame:
    """Daily OHLC for a US ETF / equity from the QuantConnect Lean sample data.

    Coverage: 1998-01-02 to 2021-03-31. Price units in the zip are stored as
    integer "deci-cents" (price * 10000); we rescale to dollars on load.
    Confirmed reachable: SPY, QQQ, IWM, AAPL, EEM. Others return 404.
    """
    t = ticker.lower()
    cache = CACHE_DIR / f"{t.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(f"{LEAN_EQUITY_BASE}/{t}.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        name = zf.namelist()[0]
        with zf.open(name) as f:
            df = pd.read_csv(
                f,
                header=None,
                names=["ts", "open", "high", "low", "close", "volume"],
            )
    df["ts"] = pd.to_datetime(df["ts"].str.split(" ").str[0], format="%Y%m%d", utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float) / 10000.0
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX rate of pair (e.g. 'EURUSD'). Source: FRED via datasets/exchange-rates.

    Returned columns are OHLC with open=high=low=close=rate, mirroring the
    coinmetrics convention (FRED has no intraday OHLC, only daily close).
    """
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    country = None
    convention = None
    for c, (p, mode) in FX_COUNTRY_TO_BASE.items():
        if p == pair:
            country, convention = c, mode
            break
    if country is None:
        raise RuntimeError(f"FX pair {pair} not in FX_COUNTRY_TO_BASE map")
    raw_bytes = _http_get(FX_URL)
    raw = pd.read_csv(io.BytesIO(raw_bytes))
    raw = raw[raw["Country"] == country].copy()
    rate = raw["Exchange rate"].astype(float)
    if convention == "invert":
        rate = 1.0 / rate
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(raw["Date"], utc=True),
            "open": rate.values,
            "high": rate.values,
            "low": rate.values,
            "close": rate.values,
            "volume": 0.0,
        }
    )
    df = df.dropna(subset=["close"])
    df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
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


def join_pair(a: pd.DataFrame, b: pd.DataFrame, name_a: str, name_b: str) -> pd.DataFrame:
    """Inner-join two ts-indexed bar frames on ts. Returns a wide close panel.

    Output: DataFrame indexed by ts (UTC) with two columns [name_a, name_b]
    holding the close prices. Drops rows where either close is NaN.
    """
    aa = a.set_index("ts")["close"].rename(name_a)
    bb = b.set_index("ts")["close"].rename(name_b)
    out = pd.concat([aa, bb], axis=1, join="inner").dropna()
    out.index = pd.DatetimeIndex(out.index, name="ts")
    return out
