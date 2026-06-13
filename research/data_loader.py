"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The two free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.

These files cover at least 2018→present, which is the 5-year horizon the
task requires. SPY / AAPL daily OHLC could not be fetched within the
sandbox; this constraint is recorded under research/meta/.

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
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"

# US equity / ETF daily OHLCV from a redistributable GitHub-hosted dataset.
# The repository big_movers ships per-ticker CSVs under collected_stocks/ plus
# a root-level SPY history. Verified accessible from the sandbox allowlist on
# 2026-06-13. Both files cover 2000-01-04 -> 2026-03-20 (depending on listing).
BIGMOVERS_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main"

# SPY is at the repository root with a different file naming convention and
# a MM/DD/YYYY date column; everything else under collected_stocks/ uses
# YYYY-MM-DD. Both schemas are handled inside ``fetch_equity``.
_BIGMOVERS_EQUITY_PATHS = {
    "SPY": "SPY%20Historical%20Data.csv",
    "AAPL": "collected_stocks/AAPL.csv",
    "GOOGL": "collected_stocks/GOOGL.csv",
    "AMZN": "collected_stocks/AMZN.csv",
    "META": "collected_stocks/META.csv",
    "NVDA": "collected_stocks/NVDA.csv",
    "TSLA": "collected_stocks/TSLA.csv",
    "BAC": "collected_stocks/BAC.csv",
}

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


def fetch_equity(symbol: str) -> pd.DataFrame:
    """Daily OHLCV for a US equity / ETF from the big_movers GitHub dataset.

    Returns the standard six-column bar frame (ts, open, high, low, close,
    volume) sorted ascending with a UTC ts column. The dataset's date
    formatting differs by ticker (SPY uses ``MM/DD/YYYY``, others use ISO);
    both are handled below. Cached to ``research/data/<symbol>.parquet``.
    """
    if symbol not in _BIGMOVERS_EQUITY_PATHS:
        raise ValueError(
            f"{symbol} not in available equity set {sorted(_BIGMOVERS_EQUITY_PATHS.keys())}"
        )
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        path = _BIGMOVERS_EQUITY_PATHS[symbol]
        url = f"{BIGMOVERS_BASE}/{path}"
        raw = _http_get(url)
        df = pd.read_csv(io.BytesIO(raw))
        # Drop the unnamed row-index column the collected_stocks/ files carry.
        df = df.loc[:, [c for c in df.columns if not c.startswith("Unnamed")]]
        # Normalize column case. The SPY root file uses Title Case;
        # collected_stocks/ files use Title Case too; both are upper-first.
        col_map = {c: c.lower() for c in df.columns}
        df = df.rename(columns=col_map)
        # ts column: some files name it "datetime", some "date".
        ts_col = "datetime" if "datetime" in df.columns else "date"
        # Parse: tolerate both MM/DD/YYYY and YYYY-MM-DD by letting pandas
        # infer, with utc=True for timezone normalization.
        df["ts"] = pd.to_datetime(df[ts_col], utc=True, format="mixed")
        df = df[["ts", "open", "high", "low", "close", "volume"]].copy()
        df = df.sort_values("ts").reset_index(drop=True)
        # Coerce numerics — TSLA's first few rows carry a stray text column
        # that breaks dtype inference if we don't.
        for c in ("open", "high", "low", "close", "volume"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["close"]).reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_equity_panel(symbols: list[str], start: str, end: str | None = None) -> pd.DataFrame:
    """Build a wide (ts x asset) close panel across multiple equity tickers.

    Aligns each ticker on its own UTC daily bar index, then concats on the
    union of dates and forward-fills NaNs cautiously: NaN at the start of an
    asset's record (pre-listing) is left as NaN; NaN inside an asset's
    record (rare data gaps, e.g. a missed bar) is forward-filled by the
    portfolio engine downstream. Strategies must tolerate leading NaNs.
    """
    frames: dict[str, pd.Series] = {}
    union_index: pd.DatetimeIndex | None = None
    for sym in symbols:
        df = fetch_equity(sym)
        df = slice_window(df, start, end)
        s = pd.Series(df["close"].values, index=pd.DatetimeIndex(df["ts"]), name=sym)
        frames[sym] = s
        union_index = s.index if union_index is None else union_index.union(s.index)
    assert union_index is not None
    out = pd.concat(
        [frames[s].reindex(union_index) for s in symbols],
        axis=1,
        keys=symbols,
    )
    out.columns = symbols  # flatten in case of MultiIndex column collapse
    out.index.name = "ts"
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
