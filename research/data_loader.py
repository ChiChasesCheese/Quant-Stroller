"""Fetch and cache real daily time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt / Yahoo /
Stooq / Alpaca / FRED. The free, redistributable, daily-resolution sources
that work from inside this allowlist are:

  - ``SteelCerberus/us-market-data`` — daily S&P 500 (SPY) Close +
    Adjusted Close from 1885 through the most-recent push. Close-only (no
    intraday OHL), but that is sufficient for close-to-close strategies.
  - ``ejtraderLabs/historical-data`` — daily OHLC for major forex pairs
    (EUR/USD, USD/JPY, USD/CHF, GBP/USD, AUD/USD, ...) and XAU/USD,
    covering ~2012 to early-2022. The forex price column is in "fixed-pip"
    units (≈ rate x 1e5) but the bar geometry is preserved, so returns
    and any return-based strategy are scale-invariant.
  - ``datasets/finance-vix`` (PDDL) — CBOE VIX daily OHLC, 1990-present.
  - ``coinmetrics/data`` (MIT) — crypto reference rates (close only).
    Used only as a *robustness check*, never as primary acceptance evidence
    per the meta-instruction barring crypto-only validation.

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
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/main/data/vix-daily.csv"
SPY_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
FOREX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def _close_only_bars(ts: pd.Series, close: pd.Series) -> pd.DataFrame:
    """Synthesize an OHLC bars frame from a close-only series.

    For close-to-close strategies (every strategy considered here), the
    intraday geometry is irrelevant: returns, rolling vols, momentum signals
    all consume only ``close``. We populate ``open=high=low=close`` purely
    to satisfy the engine's column-schema contract.
    """
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(ts, utc=True),
            "open": close.astype(float),
            "high": close.astype(float),
            "low": close.astype(float),
            "close": close.astype(float),
            "volume": 0.0,
        }
    )
    return df.sort_values("ts").reset_index(drop=True)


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
    out = _close_only_bars(df[ts_col], df["PriceUSD"])
    out.to_parquet(cache)
    return out


def fetch_vix() -> pd.DataFrame:
    """Daily CBOE VIX OHLC from datasets/finance-vix.

    The upstream date format changed from ``%m/%d/%Y`` to ISO ``%Y-%m-%d``
    at some point; ``pd.to_datetime`` with no format infers either.
    """
    cache = CACHE_DIR / "VIX.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(VIX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    df = df[["ts", "open", "high", "low", "close"]].copy()
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_us_equity_close(adjusted: bool = True) -> pd.DataFrame:
    """SPY (S&P 500) total-return close from SteelCerberus/us-market-data.

    The repo publishes a single dividend-reinvested SPY series back to
    1885 (synthesized from Shiller + FRED before SPY's 1993 inception).
    We use Adjusted Close by default because the dividend re-investment
    matters for momentum/vol-regime calibration over multi-year horizons.

    Returns a close-only bars frame (open=high=low=close).
    """
    cache = CACHE_DIR / ("SPY_TR.parquet" if adjusted else "SPY.parquet")
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    px_col = "Adjusted Close" if adjusted else "Close"
    if px_col not in df.columns:
        raise RuntimeError(f"missing column {px_col!r}; got {list(df.columns)}")
    out = _close_only_bars(df["Date"], df[px_col])
    out.to_parquet(cache)
    return out


def fetch_forex_d1(pair: str) -> pd.DataFrame:
    """Daily OHLC for a forex pair (EURUSD, USDJPY, GBPUSD, ...) from
    ``ejtraderLabs/historical-data``.

    The upstream price column is in fixed-pip units (≈ rate x 1e5). Because
    every strategy we evaluate is return-based (pct_change), the absolute
    scale is irrelevant — we pass the raw values through unchanged.
    Timestamp is the bar-close date in UTC.
    """
    sym = pair.upper().replace("/", "")
    cache = CACHE_DIR / f"{sym}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{FOREX_BASE}/{sym}/{sym}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    if not {"date", "open", "high", "low", "close"}.issubset(df.columns):
        raise RuntimeError(f"unexpected forex CSV schema for {sym}: {list(df.columns)}")
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(df["date"], utc=True),
            "open": df["open"].astype(float),
            "high": df["high"].astype(float),
            "low": df["low"].astype(float),
            "close": df["close"].astype(float),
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
