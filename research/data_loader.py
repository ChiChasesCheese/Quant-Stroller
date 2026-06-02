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
  - ``QuantConnect/Lean`` (Apache 2.0) shipping daily OHLCV zips for SPY,
    QQQ, IWM, AAPL, IBM, BAC, AIG, EEM, GOOG, GOOGL, USO etc. covering
    1998-01-02 to 2021-03-31. Prices stored in deci-cents (x 10000); we
    rescale to USD here. Daily bars are not dividend-adjusted — fine for
    strategy-on-strategy comparison; total-return adjustment would add
    ~2 %/year of CAGR for SPY-like ETFs and is disclosed in research notes.

Together these cover crypto since 2018, VIX since 1990, and US equities
since 1998. SPY/QQQ/AAPL daily OHLC are now reachable inside the sandbox;
the previous round's bottleneck is partially resolved (#2 in
``research/meta/2026-05-07-bottlenecks.md``). Data 2021-04 → present for US
equities still requires an allowlist extension to yfinance / Alpaca / etc.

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
    """Daily CBOE VIX OHLC from datasets/finance-vix.

    The upstream CSV's date column has flipped between ``%m/%d/%Y`` and ISO
    ``%Y-%m-%d`` over time. We let pandas infer it (``format=None``) rather
    than hard-coding either, which is what broke the previous round's cache.
    """
    cache = CACHE_DIR / "VIX.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(VIX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_lean_equity(symbol: str) -> pd.DataFrame:
    """Fetch a QuantConnect/Lean equity daily zip. Returns OHLCV bars (daily, UTC).

    Lean's free sample equity data stores prices as integers in 1/10000 of a
    dollar (deci-cents). We rescale to dollars on load. Volume is raw shares.
    """
    cache = CACHE_DIR / f"{symbol.upper()}_lean.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    url = f"{LEAN_EQUITY_BASE}/{symbol.lower()}.zip"
    raw = _http_get(url)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        members = [m for m in zf.namelist() if m.endswith(".csv")]
        if not members:
            raise RuntimeError(f"no csv inside lean zip for {symbol}")
        with zf.open(members[0]) as f:
            df = pd.read_csv(
                f,
                header=None,
                names=["ts_raw", "open", "high", "low", "close", "volume"],
                dtype={
                    "ts_raw": str,
                    "open": float,
                    "high": float,
                    "low": float,
                    "close": float,
                    "volume": float,
                },
            )

    df["ts"] = pd.to_datetime(df["ts_raw"].str.slice(0, 8), format="%Y%m%d", utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] / 10000.0
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_equity(symbol: str) -> pd.DataFrame:
    """Convenience: try Lean first; raises if symbol not in the Lean sample set."""
    return fetch_lean_equity(symbol)


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


def merge_with_vix(equity: pd.DataFrame, vix: pd.DataFrame) -> pd.DataFrame:
    """Inner-join an equity bars frame with VIX on date, attach ``vix_close``.

    Returns a frame with the original equity OHLCV columns plus ``vix_close``.
    Bars where VIX is missing are dropped — alignment is the safe default
    because a VIX-conditioned strategy with NaN VIX cannot decide anyway.
    """
    eq = equity.copy()
    vx = vix[["ts", "close"]].rename(columns={"close": "vix_close"}).copy()
    eq["date"] = eq["ts"].dt.normalize()
    vx["date"] = vx["ts"].dt.normalize()
    merged = eq.merge(vx[["date", "vix_close"]], on="date", how="inner")
    merged = merged.drop(columns=["date"]).sort_values("ts").reset_index(drop=True)
    return merged
