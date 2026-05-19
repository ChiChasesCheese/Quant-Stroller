"""Traditional-market (FX + equities) data loaders that work inside the
sandbox's raw.githubusercontent.com-only allowlist.

The repo's data layer ``quant.data.sources`` includes yfinance / ccxt / alpaca
adapters but every one of them needs an outbound network host that this
sandbox blocks. The only host reachable here is ``raw.githubusercontent.com``,
so for validating a strategy on traditional markets we have to pull from
GitHub-hosted CSV datasets.

Sources used
~~~~~~~~~~~~
- ejtraderLabs/historical-data (master branch) — daily OHLC for major FX
  pairs, 2012-12-04 to 2022-03-04 (~9.2 years). Columns:
      Date, open, high, low, close, tick_volume
  Pairs available with full coverage: EURUSD, GBPUSD, USDJPY, USDCHF,
  AUDUSD, USDCAD.

- szrlee/Stock-Time-Series-Analysis (master branch) — daily OHLC for 31
  Dow Jones / large-cap stocks, 2006-01-03 to 2017-12-29 (12 years).
  Columns: Date, Open, High, Low, Close, Volume, Name.
  Symbols available: AAPL, MSFT, JPM, JNJ, GS, IBM, KO, XOM, etc.

- FarhanAli97/Apple-AAPL-Stock-Data-1980-to-December-2024 — single-symbol
  AAPL daily OHLC, 1980-12-12 to 2024-11-29.

All three repos are cached locally under ``research/data/`` as parquet for
fast repeated runs. Delete a cache file to force a re-pull.

We do not commit cached parquet files to git (``research/data/`` is in the
repo's ``.gitignore`` indirectly via the parquet extension). The cache is
purely an agent-runtime optimization.

Returned DataFrame contract
~~~~~~~~~~~~~~~~~~~~~~~~~~~
All loaders return ``pd.DataFrame`` with columns ``[ts, open, high, low,
close, volume]``, ``ts`` is UTC-aware ``datetime64[ns, UTC]``, sorted
ascending, no duplicate timestamps, no NaN closes. This matches the
``DataSource.fetch_bars`` contract in ``quant.data.base`` so the same
DataFrame can flow through any existing strategy / engine in the repo.
"""

from __future__ import annotations

import io
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

FX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
EQUITY_PANEL = (
    "https://raw.githubusercontent.com/szrlee/Stock-Time-Series-Analysis/"
    "master/data/all_stocks_2006-01-01_to_2018-01-01.csv"
)
AAPL_LONG = (
    "https://raw.githubusercontent.com/FarhanAli97/"
    "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
    + urllib.parse.quote("Apple (AAPL) From 1980 To Dec-2024.csv")
)
UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def _normalize(df: pd.DataFrame, ts_col: str) -> pd.DataFrame:
    df = df.rename(columns={c: c.lower() for c in df.columns}).copy()
    df["ts"] = pd.to_datetime(df[ts_col.lower()], utc=True)
    out = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    out = out.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    out = out.drop_duplicates(subset=["ts"]).reset_index(drop=True)
    return out


# ---------------------------------------------------------------------------
# Foreign exchange (ejtraderLabs)
# ---------------------------------------------------------------------------


def fetch_fx_daily(pair: str) -> pd.DataFrame:
    """Daily OHLC for an FX major. ``pair`` is six letters like 'EURUSD'."""
    pair = pair.upper()
    cache = CACHE_DIR / f"fx_{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    url = f"{FX_BASE}/{pair}/{pair}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    # Schema: Date, open, high, low, close, tick_volume
    df = df.rename(columns={"tick_volume": "volume"})
    out = _normalize(df, ts_col="Date")
    out.to_parquet(cache)
    return out


# ---------------------------------------------------------------------------
# Equities (szrlee 30-stock panel, 2006-2017)
# ---------------------------------------------------------------------------


def fetch_equity_panel() -> pd.DataFrame:
    """All 31 stocks at once as a long-format frame with a ``name`` column.

    This loader caches the whole panel in one parquet so callers can slice
    without re-downloading 4.5 MB per ticker.
    """
    cache = CACHE_DIR / "equity_panel_2006_2017.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    raw = _http_get(EQUITY_PANEL, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df = df.rename(columns={c: c.lower() for c in df.columns})
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    out = df[["ts", "open", "high", "low", "close", "volume", "name"]].copy()
    out = out.dropna(subset=["close"]).sort_values(["name", "ts"]).reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_equity(symbol: str) -> pd.DataFrame:
    """Daily OHLC for one Dow Jones large-cap (2006-2017 coverage)."""
    panel = fetch_equity_panel()
    out = panel[panel["name"] == symbol.upper()].drop(columns=["name"]).copy()
    if out.empty:
        raise KeyError(
            f"symbol {symbol} not in equity panel; available: {sorted(panel['name'].unique())}"
        )
    return out.reset_index(drop=True)


# ---------------------------------------------------------------------------
# AAPL long history (FarhanAli97)
# ---------------------------------------------------------------------------


def fetch_aapl_long() -> pd.DataFrame:
    """AAPL daily OHLC 1980-2024 (44 years)."""
    cache = CACHE_DIR / "aapl_long.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(AAPL_LONG, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df = df.rename(columns={c: c.lower() for c in df.columns})
    # The ts string carries a -05:00 offset; pd.to_datetime handles it,
    # but we want pure UTC. Convert robustly.
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    out = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    out = out.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def two_asset_close_panel(
    a: pd.DataFrame,
    b: pd.DataFrame,
    name_a: str,
    name_b: str,
) -> pd.DataFrame:
    """Inner-join two bar frames on ``ts`` to a wide close panel."""
    aa = a.set_index("ts")["close"].rename(name_a)
    bb = b.set_index("ts")["close"].rename(name_b)
    panel = pd.concat([aa, bb], axis=1, join="inner").sort_index()
    panel = panel.dropna()
    return panel


def slice_panel(panel: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    s = pd.Timestamp(start, tz="UTC")
    out = panel[panel.index >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out.index <= e]
    return out
