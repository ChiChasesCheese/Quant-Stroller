"""Loaders for the VRP validation harness.

Only ``raw.githubusercontent.com`` is on this sandbox's egress allowlist
(documented in ``research/meta/2026-05-07-bottlenecks.md``). The three
series we need are all reachable from there:

  - ``vijinho/sp500``       S&P 500 daily OHLC 1950→2018-12.
  - ``datasets/finance-vix`` CBOE VIX daily OHLC 1990→present.
  - ``datasets/exchange-rates`` daily close FX rate vs USD 1971→present
    (~23 currencies).

Loaders cache to ``research/data/`` so re-runs are offline.

NOTE on ``data_loader.fetch_vix``: the existing loader hard-codes a
``%m/%d/%Y`` date format that does not match the *actual* CSV (it ships
ISO-8601 dates). We re-implement here to be defensive, rather than
silently relying on that buggy loader.
"""

from __future__ import annotations

import io
import subprocess
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

SP500_URL = "https://raw.githubusercontent.com/vijinho/sp500/master/csv/sp500.csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    """Fetch ``url`` returning raw bytes.

    urllib.request occasionally fails with IncompleteRead on the large FX
    CSV (chunked transfer + slow proxy). Fall back to curl, which streams
    cleanly and is already on PATH in this sandbox.
    """
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return bytes(r.read())
    except Exception:
        proc = subprocess.run(
            ["curl", "-sSfL", "--max-time", str(int(timeout)), url],
            capture_output=True,
            check=True,
        )
        return bytes(proc.stdout)


def fetch_sp500() -> pd.DataFrame:
    """Daily S&P 500 OHLC (1950→2018-12). Columns: ts, open, high, low, close, volume."""
    cache = CACHE_DIR / "SP500.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SP500_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    out = pd.DataFrame(
        {
            "ts": df["ts"],
            "open": df["Open"].astype(float),
            "high": df["High"].astype(float),
            "low": df["Low"].astype(float),
            "close": df["Close"].astype(float),
            "volume": df["Volume"].astype(float),
        }
    )
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_vix() -> pd.DataFrame:
    """Daily CBOE VIX OHLC (1990→present)."""
    cache = CACHE_DIR / "VIX.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(VIX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    out = pd.DataFrame(
        {
            "ts": df["ts"],
            "open": df["open"].astype(float),
            "high": df["high"].astype(float),
            "low": df["low"].astype(float),
            "close": df["close"].astype(float),
            "volume": 0.0,
        }
    )
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily FX rate vs USD for a single ``country`` row in datasets/exchange-rates.

    The CSV is *currency per USD* (so ``Australia`` is AUD per USD, i.e.
    the inverse of the AUDUSD spot price most traders quote). We invert
    here so the returned ``close`` is USD-per-foreign (e.g. dollars per
    AUD = AUDUSD), which is the convention all later code uses.

    Returns columns: ts, open, high, low, close, volume — open/high/low
    are filled with ``close`` since the source is close-only.
    """
    cache = CACHE_DIR / f"FX_{country.replace(' ', '_')}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    full = pd.read_csv(io.BytesIO(raw))
    sub = full[full["Country"] == country].copy()
    if sub.empty:
        raise RuntimeError(f"No FX rows for country={country!r}")
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
    sub["rate"] = pd.to_numeric(sub["Exchange rate"], errors="coerce")
    sub = sub.dropna(subset=["rate"])
    sub = sub[sub["rate"] > 0.0]
    sub["close"] = 1.0 / sub["rate"]  # foreign-per-USD -> USD-per-foreign
    out = pd.DataFrame(
        {
            "ts": sub["ts"],
            "open": sub["close"],
            "high": sub["close"],
            "low": sub["close"],
            "close": sub["close"],
            "volume": 0.0,
        }
    )
    out = out.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def join_vix(bars: pd.DataFrame, vix: pd.DataFrame) -> pd.DataFrame:
    """Left-join VIX close onto ``bars`` by date (UTC midnight), forward-fill
    holiday-misalignment gaps. Drop leading rows where VIX has no value."""
    b = bars[["ts", "open", "high", "low", "close", "volume"]].copy()
    v = vix[["ts", "close"]].rename(columns={"close": "vix_close"})
    b["date"] = b["ts"].dt.floor("D")
    v["date"] = v["ts"].dt.floor("D")
    j = b.merge(v[["date", "vix_close"]], on="date", how="left")
    j["vix_close"] = j["vix_close"].ffill()
    j = j.dropna(subset=["vix_close"]).reset_index(drop=True)
    return j.drop(columns=["date"])[["ts", "open", "high", "low", "close", "volume", "vix_close"]]


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


if __name__ == "__main__":
    sp = fetch_sp500()
    vx = fetch_vix()
    aud = fetch_fx("Australia")
    print(f"S&P500  : {sp['ts'].min()} -> {sp['ts'].max()}  ({len(sp)} bars)")
    print(f"VIX     : {vx['ts'].min()} -> {vx['ts'].max()}  ({len(vx)} bars)")
    print(f"AUD/USD : {aud['ts'].min()} -> {aud['ts'].max()}  ({len(aud)} bars)")
    j = join_vix(sp, vx)
    print(f"SP+VIX  : {j['ts'].min()} -> {j['ts'].max()}  ({len(j)} bars)")
