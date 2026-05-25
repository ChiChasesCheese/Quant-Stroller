"""Data loaders for the pairs-trading study.

The agent sandbox blocks all outbound hosts except ``raw.githubusercontent.com``
(an egress proxy returns ``403 Host not in allowlist`` for everything else, so
yfinance / ccxt / Stooq / Yahoo are all unreachable). We therefore pull daily
OHLC that is *committed as plain CSV* to public GitHub repos and cache it under
``research/data/``:

  - **US equities** — ``plotly/datasets/all_stocks_5yr.csv``: every S&P 500
    constituent, daily OHLCV, 2013-02-08 → 2018-02-07 (the well-known Kaggle
    "S&P 500" dataset). This is our primary, traditional-market test bed; it
    spans the 2014 melt-up, the 2015-16 oil crash / China-devaluation selloff,
    and the early-2018 vol spike.
  - **FX majors** — ``ejtraderLabs/historical-data/<PAIR>/<PAIR>d1.csv``:
    EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, daily, 2012 → 2022-03. Used as an
    independent traditional-market cross-check. Prices are MetaTrader-scaled
    (e.g. EURUSD 1.3094 stored as 130935); since every signal here is built
    from log-spreads and percentage returns, the constant scale cancels and
    we leave it untouched.

All frames are returned in the repo's canonical schema:
``[ts, open, high, low, close, volume]``, ``ts`` tz-aware UTC, sorted ascending.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

_EQUITY_URL = "https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv"
_FX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
_UA = {"User-Agent": "Mozilla/5.0"}

FX_PAIRS = ("EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD")


def _http_get(url: str, timeout: float = 90.0) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def _equity_panel() -> pd.DataFrame:
    """Full S&P 500 daily OHLCV table (cached). Columns incl. ``Name`` ticker."""
    cache = CACHE_DIR / "sp500_5yr.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(_EQUITY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df = df.sort_values(["Name", "date"]).reset_index(drop=True)
    df.to_parquet(cache)
    return df


def get_equity(ticker: str) -> pd.DataFrame:
    """Daily OHLCV bars for one S&P 500 ticker in canonical schema."""
    panel = _equity_panel()
    sub = panel[panel["Name"] == ticker]
    if sub.empty:
        raise KeyError(f"ticker {ticker!r} not in S&P 500 dataset")
    out = sub.rename(columns={"date": "ts"})[
        ["ts", "open", "high", "low", "close", "volume"]
    ].copy()
    out = out.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    return out


def get_fx(pair: str) -> pd.DataFrame:
    """Daily OHLC bars for one FX major (e.g. ``EURUSD``) in canonical schema."""
    pair = pair.upper()
    cache = CACHE_DIR / f"fx_{pair}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(f"{_FX_BASE}/{pair}/{pair}d1.csv")
        df = pd.read_csv(io.BytesIO(raw))
        df["ts"] = pd.to_datetime(df["Date"], utc=True)
        df["volume"] = df.get("tick_volume", 0.0)
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df = df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def aligned_closes(bars_a: pd.DataFrame, bars_b: pd.DataFrame) -> pd.DataFrame:
    """Inner-join two bars frames on ``ts``; return a 2-column close panel.

    Columns are named ``a`` and ``b`` and the index is the shared UTC trading
    days, so callers can take logs / returns without worrying about calendar
    misalignment.
    """
    a = bars_a.set_index("ts")["close"].astype(float).rename("a")
    b = bars_b.set_index("ts")["close"].astype(float).rename("b")
    panel = pd.concat([a, b], axis=1, join="inner").dropna()
    return panel.sort_index()
