"""Fetch and cache daily OHLC for a small US large-cap equity universe.

Why this file exists
--------------------
The agent sandbox blocks every outbound host except ``raw.githubusercontent.com``
(yfinance / ccxt / Yahoo / Stooq / Alpaca all return 403 — see
``research/meta/2026-05-07-bottlenecks.md`` and the 2026-05-27 meta note). The
previous research round therefore fell back to crypto (coinmetrics) + VIX, which
the current mandate explicitly forbids as a *primary* validation market.

This module finds the one traditional-market equity source reachable from inside
the allowlist: the ``kalilurrahman/<Company>Stockdata`` repos, each holding a
single ``*_stock_history.csv`` with columns
``Date,Adj Close,Close,High,Low,Open,Volume``. These files are **auto-adjusted**
(``Close == Adj Close`` throughout, i.e. split- and dividend-adjusted), daily,
and run from each ticker's IPO through ~2026-04. That makes ``Close`` the correct
return series — no split discontinuities to corrupt mean-reversion signals.

Coverage caveat: this is 14 highly liquid but *highly tech-concentrated* names.
It is adequate for single-name / small-basket experiments but **too narrow and
too co-trending** to validate breadth-dependent cross-sectional anomalies. See
the 2026-05-27 meta note for the full diagnosis.

Files are cached under ``research/data/<TICKER>.parquet``; delete to force a
re-pull.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

RAW_BASE = "https://raw.githubusercontent.com/kalilurrahman"
UA = {"User-Agent": "Mozilla/5.0"}

# ticker -> (repo name, csv file name).  All on the ``main`` branch.
REPOS: dict[str, tuple[str, str]] = {
    "AAPL": ("APPLEStockdata", "Apple_stock_history.csv"),
    "MSFT": ("MSFTStockdata", "Microsoft_stock_history.csv"),
    "NVDA": ("NVidiaStockdata", "NVidia_stock_history.csv"),
    "META": ("FBStockData", "FB_stock_history.csv"),
    "NFLX": ("NFLXStockData", "Netflix_stock_history.csv"),
    "CRM": ("SalesforceStockdata", "Salesforce_stock_history.csv"),
    "PLTR": ("PalantirStockdata", "Palantir_stock_history.csv"),
    "ACN": ("ACNData", "Accenture_stock_history.csv"),
    "SBUX": ("Starbucks_Stock_Data", "Starbucks_stock_history.csv"),
    "KO": ("Coca-ColaStockdata", "Coca-Cola_stock_history.csv"),
    "MA": ("MasterCardStockData", "Mastercard_stock_history.csv"),
    "BRK": ("BekshireHathawayStockdata", "BekshireHathaway_stock_history.csv"),
    "UNH": ("UnitedHealthCareStockdata", "UnitedHealthCare_stock_history.csv"),
    "DELL": ("DELLStockData", "DELL_stock_history.csv"),
}

UNIVERSE: list[str] = list(REPOS)

OHLCV_COLS = ["ts", "open", "high", "low", "close", "volume"]


def _http_get(url: str, timeout: float = 40.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def fetch_equity(ticker: str) -> pd.DataFrame:
    """Fetch one ticker's daily OHLCV bars (UTC, sorted, deduped).

    Returns a frame with columns ``[ts, open, high, low, close, volume]`` where
    ``close`` is the split/dividend-adjusted close (the source's ``Close`` column
    equals its ``Adj Close``). Cached as parquet.
    """
    if ticker not in REPOS:
        raise KeyError(f"{ticker} not in universe; known: {sorted(REPOS)}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    repo, fn = REPOS[ticker]
    raw = _http_get(f"{RAW_BASE}/{repo}/main/{fn}")
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["ts"] = pd.to_datetime(df["Date"], utc=True, errors="coerce")
    df = df.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    df = df[OHLCV_COLS].dropna(subset=["ts", "close"])
    df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def load_panel(
    tickers: list[str] | None = None,
    field: str = "close",
    start: str | None = "2018-01-01",
    end: str | None = None,
) -> pd.DataFrame:
    """Return a wide (ts x ticker) panel of one OHLCV field.

    Leading NaNs are preserved for names that listed after ``start`` (e.g. PLTR
    IPO'd 2020-09) — the same convention ``PortfolioStrategy`` subclasses already
    tolerate.
    """
    tickers = tickers or UNIVERSE
    cols = {t: fetch_equity(t).set_index("ts")[field] for t in tickers}
    panel = pd.DataFrame(cols).sort_index()
    if start is not None:
        panel = panel[panel.index >= pd.Timestamp(start, tz="UTC")]
    if end is not None:
        panel = panel[panel.index <= pd.Timestamp(end, tz="UTC")]
    return panel


if __name__ == "__main__":
    p = load_panel()
    print(f"panel {p.shape}  {p.index.min().date()} -> {p.index.max().date()}")
    for t in UNIVERSE:
        s = p[t].dropna()
        print(f"  {t:5s} {len(s):5d} bars  {s.index.min().date()} -> {s.index.max().date()}")
