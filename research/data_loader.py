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
  - ``willhjw/big_movers`` (MIT licence) for SPY daily OHLC, 2000-06-08
    to 2026-03-20 — used as the primary traditional-market anchor.
  - ``datasets/exchange-rates`` (Federal Reserve H.10, public domain) for
    daily FX reference rates back to 1999 (Euro) and 1971 (others).
    Close-only series; we synthesize OHLC = close just as with crypto.

SPY's history through 2026 plus FX through 2026-05 lets the validation
satisfy the brief's "at least 2 traditional-market instruments" rule.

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
SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
FED_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# Country names as they appear in the Fed exchange-rates dataset and the
# direction the rate is quoted in. ``invert=True`` means the Fed column is
# quoted as "foreign currency per 1 USD" while the canonical trader-facing
# quote is "USD per 1 foreign unit" (so we 1/x to get the conventional pair).
_FED_FX_SPEC: dict[str, tuple[str, bool]] = {
    "EURUSD": ("Euro", True),
    "GBPUSD": ("United Kingdom", True),
    "AUDUSD": ("Australia", True),
    # USD-base pairs: Fed column is already "X per 1 USD" which matches the
    # trader quote (e.g. USDJPY = JPY per 1 USD).
    "USDJPY": ("Japan", False),
    "USDCHF": ("Switzerland", False),
    "USDCAD": ("Canada", False),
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


def fetch_spy() -> pd.DataFrame:
    """SPY daily OHLCV (true OHLC, not synthesized) from willhjw/big_movers.

    Range as of 2026-06: 2000-01-03 to 2026-03-20. Columns returned in the
    repo's canonical order: ts/open/high/low/close/volume, UTC-sorted.
    """
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["DateTime"], format="%m/%d/%Y", utc=True)
    df = df.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    out = (
        df[["ts", "open", "high", "low", "close", "volume"]]
        .sort_values("ts")
        .drop_duplicates(subset="ts")
        .reset_index(drop=True)
    )
    out.to_parquet(cache)
    return out


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX close from the Fed H.10 (``datasets/exchange-rates``).

    ``pair`` must be one of the keys in ``_FED_FX_SPEC`` (e.g. ``EURUSD``,
    ``USDJPY``, ``GBPUSD``). The Fed file is close-only — we synthesize
    OHLC = close, matching the convention used for crypto in this module.
    """
    if pair not in _FED_FX_SPEC:
        raise ValueError(f"unsupported FX pair {pair!r}; choose from {sorted(_FED_FX_SPEC)}")
    country, invert = _FED_FX_SPEC[pair]
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    # The Fed file ships every currency in long form. Cache the wide file
    # once so subsequent FX fetches reuse it.
    raw_cache = CACHE_DIR / "_fed_fx_raw.parquet"
    if raw_cache.exists():
        full = pd.read_parquet(raw_cache)
    else:
        raw = _http_get(FED_FX_URL)
        full = pd.read_csv(io.BytesIO(raw))
        full["ts"] = pd.to_datetime(full["Date"], utc=True)
        full.to_parquet(raw_cache)
    sub = full[full["Country"] == country].copy()
    sub = sub.rename(columns={"Exchange rate": "rate"})
    sub = sub.dropna(subset=["rate"])
    if invert:
        sub["close"] = 1.0 / sub["rate"].astype(float)
    else:
        sub["close"] = sub["rate"].astype(float)
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = (
        sub[["ts", "open", "high", "low", "close", "volume"]]
        .sort_values("ts")
        .drop_duplicates(subset="ts")
        .reset_index(drop=True)
    )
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
