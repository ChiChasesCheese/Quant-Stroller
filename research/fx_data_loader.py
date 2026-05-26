"""Fetch and cache daily FX bars from the ``ejtraderLabs/historical-data``
GitHub mirror (the only host reachable from this agent sandbox is
``raw.githubusercontent.com``; yfinance / ccxt are blocked — see
``research/meta``).

The mirror stores MetaTrader-style "points" (EURUSD 1.30935 -> 130935). We
keep the raw integer scale: every downstream computation here is either a
log-spread (per-series scale folds into the regression intercept) or a simple
return (scale cancels in ``pct_change``), so no per-instrument divisor is
needed and no scaling bug can creep in.

Coverage: 12 majors / crosses, daily, 2012-12-04 -> 2022-03-04 (~2400 bars).
Files cache under ``research/data/fx_<PAIR>.parquet``.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
UA = {"User-Agent": "Mozilla/5.0"}

PAIRS = [
    "EURUSD",
    "GBPUSD",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "USDJPY",
    "EURJPY",
    "GBPJPY",
    "AUDJPY",
    "EURGBP",
    "EURCHF",
    "XAUUSD",
]


def _http_get(url: str, timeout: float = 40.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily OHLC bars for an FX ``pair`` (e.g. ``EURUSD``), UTC, ts-sorted."""
    cache = CACHE_DIR / f"fx_{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(f"{BASE}/{pair}/{pair}d1.csv")
    df = pd.read_csv(io.BytesIO(raw))
    df = df.rename(columns={"Date": "ts"})
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["volume"] = df.get("tick_volume", 0.0)
    df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    df = df.dropna().sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def load_panel(pairs: list[str] | None = None) -> dict[str, pd.DataFrame]:
    pairs = pairs or PAIRS
    return {p: fetch_fx(p) for p in pairs}


def aligned_close(panel: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Wide (ts x pair) close panel on the common trading calendar."""
    cols = {p: df.set_index("ts")["close"].astype(float) for p, df in panel.items()}
    return pd.DataFrame(cols).dropna()


if __name__ == "__main__":
    panel = load_panel()
    for p, df in panel.items():
        print(f"{p:8s} rows={len(df):5d}  {df['ts'].iloc[0].date()} -> {df['ts'].iloc[-1].date()}")
