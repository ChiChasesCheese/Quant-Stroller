"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The four free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``QuantConnect/Lean/Data/equity/usa/daily/*.zip`` for US equity OHLCV,
    Apache-2.0 licence. Covers SPY/QQQ/IWM/AAPL daily 1998-03 → 2021-03,
    which is sufficient for a 20-year backtest spanning the dot-com bubble,
    GFC, the 2010s bull, and the COVID crash + recovery. The bear of 2022
    is not captured by this source — disclosed in research notes.
  - ``QuantConnect/Lean/Data/forex/oanda/daily/*.zip`` for FX OHLC (EUR/USD,
    GBP/USD), 2007-2018. Used as a robustness check.

Lean zip layout: a single CSV inside named ``<symbol>.csv`` with columns
``time,open,high,low,close,volume``, prices stored as 1/10000 of a dollar
(integer cents·100, the QuantConnect daily format). Times are EST 00:00,
which we relabel to that day in UTC (a 5-hour drift is irrelevant for
daily-bar strategies — every adapter in this repo treats daily bars as
date-keyed).

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.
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
LEAN_FOREX_BASE = (
    "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/forex/oanda/daily"
)
LEAN_PRICE_SCALE = 10_000.0  # QuantConnect daily files store prices as integer * 10000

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


def _parse_lean_zip(raw: bytes, ticker: str) -> pd.DataFrame:
    """Decode a Lean daily zip into a clean OHLCV DataFrame.

    Lean format: a single CSV named ``<ticker>.csv`` whose rows are
    ``YYYYMMDD HH:MM,open*1e4,high*1e4,low*1e4,close*1e4,volume``. We strip
    the time-of-day, treat the date as UTC midnight, and divide price
    columns by 1e4 to recover dollars (or quote-currency units for FX).
    """
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        # Lean's daily zip contains a single member; find it case-insensitively.
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise RuntimeError(f"no CSV inside Lean zip for {ticker}")
        with zf.open(names[0]) as fh:
            df = pd.read_csv(
                fh,
                header=None,
                names=["ts_raw", "open", "high", "low", "close", "volume"],
            )
    if df.empty:
        return pd.DataFrame(
            columns=["ts", "open", "high", "low", "close", "volume"],
        ).astype({"open": "float64"})
    df["ts"] = pd.to_datetime(df["ts_raw"].astype(str).str.slice(0, 8), format="%Y%m%d", utc=True)
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float) / LEAN_PRICE_SCALE
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    return df.sort_values("ts").reset_index(drop=True)


def fetch_lean_equity(ticker: str) -> pd.DataFrame:
    """Fetch a US equity daily OHLCV bar series from QuantConnect Lean.

    Coverage tested in this repo: SPY (1998-2021), QQQ (1999-2021), IWM
    (2000-2021), AAPL (1998-2021). Other tickers may exist in upstream;
    not exhaustively probed. Returns the canonical six-column bars frame.
    """
    ticker_l = ticker.lower()
    cache = CACHE_DIR / f"LEAN_EQ_{ticker.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(f"{LEAN_EQUITY_BASE}/{ticker_l}.zip")
    df = _parse_lean_zip(raw, ticker_l)
    df.to_parquet(cache)
    return df


def fetch_lean_forex(pair: str) -> pd.DataFrame:
    """Fetch an FX daily OHLC bar series from QuantConnect Lean (Oanda).

    ``pair`` is the lowercase concatenation, e.g. ``"eurusd"``, ``"gbpusd"``.
    Volume column is always zero (FX has no consolidated tape). Coverage
    tested: EUR/USD and GBP/USD, both 2007-01 → 2018-12.
    """
    pair_l = pair.lower().replace("/", "")
    cache = CACHE_DIR / f"LEAN_FX_{pair_l.upper()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(f"{LEAN_FOREX_BASE}/{pair_l}.zip")
    df = _parse_lean_zip(raw, pair_l)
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
