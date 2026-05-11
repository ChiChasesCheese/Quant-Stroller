"""Fetch traditional-market daily OHLCV CSVs from public GitHub raw mirrors.

yfinance / Yahoo direct API is blocked in this sandbox; the GitHub raw
hosts below are open. We pull once into ``research/data/`` as a local
parquet cache so the backtest is reproducible and offline.

Symbols pulled:
  AAPL      US large-cap stock     (1980-12 .. 2024-11)
  EUR/USD   forex                  (2012-12 .. 2022-03)
  USD/JPY   forex                  (2012-12 .. 2022-03)
  GBP/USD   forex                  (2012-12 .. 2022-03)

All output frames carry [ts, open, high, low, close, volume] with ``ts``
tz-aware UTC and the row-order ascending, matching the project's DataSource
contract documented in CLAUDE.md.
"""

from __future__ import annotations

import io
import sys
import urllib.request
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[1] / "data"
OUT.mkdir(parents=True, exist_ok=True)

SOURCES = {
    "AAPL": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
        "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
    ),
    "EURUSD": (
        "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main/EURUSD/EURUSDd1.csv"
    ),
    "USDJPY": (
        "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main/USDJPY/USDJPYd1.csv"
    ),
    "GBPUSD": (
        "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main/GBPUSD/GBPUSDd1.csv"
    ),
}


def _normalise_aapl(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw))
    # Columns: Date, Open, High, Low, Close, Volume.  Date carries an offset.
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df = df.rename(columns=str.lower)[["ts", "open", "high", "low", "close", "volume"]]
    return df.sort_values("ts").reset_index(drop=True)


def _normalise_fx(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw))
    # ejtraderLabs scales prices by 1e5 (MT4 export) — divide back.
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float) / 1e5
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df["volume"] = df["tick_volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    return df.sort_values("ts").reset_index(drop=True)


def main() -> int:
    for sym, url in SOURCES.items():
        out = OUT / f"{sym}.parquet"
        if out.exists():
            print(f"[skip] {sym} -> {out}")
            continue
        print(f"[fetch] {sym} <- {url}")
        try:
            raw = urllib.request.urlopen(url, timeout=30).read()
        except Exception as e:
            print(f"  FAILED: {e}", file=sys.stderr)
            return 1
        df = _normalise_aapl(raw) if sym == "AAPL" else _normalise_fx(raw)
        # Sanity-check: monotone, no duplicate ts, no NaN close.
        assert df["ts"].is_monotonic_increasing, sym
        assert not df["ts"].duplicated().any(), sym
        assert df["close"].notna().all(), sym
        df.to_parquet(out)
        print(f"  -> {len(df)} rows  {df['ts'].iloc[0].date()} .. {df['ts'].iloc[-1].date()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
