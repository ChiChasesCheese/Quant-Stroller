"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The redistributable, daily-resolution sources that work from inside this
allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``ejtraderLabs/historical-data`` (MIT licence) for major FX pair and
    gold (XAUUSD) daily OHLC, 2012-12 → 2022-03 (~9 years). Prices are
    integer-scaled in the source (x1e5 for /USD pairs, x1e3 for JPY pairs);
    we rescale to natural units inside ``fetch_fx``. Used for traditional-
    markets validation of strategies in this round.
  - ``datasets/exchange-rates`` (Federal Reserve, ODC-PDDL) for daily
    foreign-exchange reference rates (close-only) 1971 → present. Used
    *only* as a coverage extension for forex strategies that need data
    beyond 2022; the close-only nature means no intra-day high/low.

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
FX_OHLC_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
FRED_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# Source-side scaling: ejtraderLabs encodes pip-prices as integers. For
# pairs quoted as MAJOR/USD or USD/MAJOR with sub-unit values (EUR/USD ≈
# 1.10, GBP/USD ≈ 1.30) the multiplier is 1e5; for JPY-cross pairs the
# raw values are stored x1e3. XAUUSD is quoted in USD per ounce (~2000)
# and stored x1e2.
_FX_SCALE: dict[str, float] = {
    "EURUSD": 1e5,
    "GBPUSD": 1e5,
    "AUDUSD": 1e5,
    "USDCHF": 1e5,
    "USDCAD": 1e5,
    "EURGBP": 1e5,
    "EURCHF": 1e5,
    "USDJPY": 1e3,
    "EURJPY": 1e3,
    "GBPJPY": 1e3,
    "AUDJPY": 1e3,
    "XAUUSD": 1e2,
}

# Mapping from "Currency name" in FRED daily.csv to a USD-base ticker.
# FRED reports foreign-per-USD (i.e. USDX), so for X/USD pairs we invert.
# Keys are the unique strings in the Country column.
_FRED_BASE: dict[str, str] = {
    "Euro": "EURUSD",  # FRED: EUR per USD → invert
    "United Kingdom": "GBPUSD",  # GBP per USD → invert
    "Australia": "AUDUSD",  # AUD per USD → invert
    "Japan": "USDJPY",  # JPY per USD → direct
    "Switzerland": "USDCHF",  # CHF per USD → direct
    "Canada": "USDCAD",  # CAD per USD → direct
}
_FRED_INVERT = {"EURUSD", "GBPUSD", "AUDUSD"}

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


def fetch_fx(pair: str) -> pd.DataFrame:
    """Fetch a daily OHLC bar frame for a major FX pair from ejtraderLabs.

    Args:
        pair: one of EURUSD / USDJPY / GBPUSD / AUDUSD / USDCHF / USDCAD /
            EURGBP / EURCHF / EURJPY / GBPJPY / AUDJPY / XAUUSD.

    Returns:
        Bar frame with columns ``[ts, open, high, low, close, volume]``,
        UTC-sorted, prices rescaled to natural units (EUR/USD ≈ 1.10,
        USD/JPY ≈ 110, XAUUSD ≈ 2000). ``volume`` is the source's
        ``tick_volume`` recast to float.
    """
    pair = pair.upper()
    if pair not in _FX_SCALE:
        raise ValueError(f"unsupported pair: {pair}; allowed = {sorted(_FX_SCALE)}")
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{FX_OHLC_BASE}/{pair}/{pair}d1.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.lower() for c in df.columns]
    scale = _FX_SCALE[pair]
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float) / scale
    df["ts"] = pd.to_datetime(df["date"], utc=True)
    df["volume"] = df["tick_volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fred_fx(pair: str) -> pd.DataFrame:
    """Fetch close-only daily FX rates from the FRED-mirrored dataset.

    Used to *extend* the FX OHLC series past the ejtraderLabs cutoff
    (2022-03). The returned frame mirrors a bar frame but ``high = low =
    open = close`` since the source is reference-rate only.

    Args:
        pair: one of EURUSD / USDJPY / GBPUSD / AUDUSD / USDCHF / USDCAD.

    Returns:
        Bar frame with columns ``[ts, open, high, low, close, volume]``,
        UTC-sorted; OHLC all equal to the daily reference close, volume=0.
    """
    pair = pair.upper()
    if pair not in _FRED_BASE.values():
        raise ValueError(
            f"unsupported pair in FRED: {pair}; allowed = {sorted(_FRED_BASE.values())}"
        )
    cache = CACHE_DIR / f"{pair}_FRED.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FRED_FX_URL)
    full = pd.read_csv(io.BytesIO(raw))
    inv_map = {v: k for k, v in _FRED_BASE.items()}
    country = inv_map[pair]
    sub = full[full["Country"] == country].copy()
    sub["close"] = sub["Exchange rate"].astype(float)
    if pair in _FRED_INVERT:
        sub["close"] = 1.0 / sub["close"]
    sub["ts"] = pd.to_datetime(sub["Date"], utc=True)
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = sub[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    out = out.reset_index(drop=True)
    out.to_parquet(cache)
    return out


def fetch_fx_extended(pair: str) -> pd.DataFrame:
    """Concatenate ejtraderLabs OHLC + FRED close-only for coverage to 2026.

    Where the two sources overlap (Dec 2012 → Mar 2022), the ejtraderLabs
    OHLC takes precedence (it carries true high/low). After the OHLC cutoff
    we append FRED close-only days (high=low=close=open). The result is a
    bar frame whose intraday range is True only up to the cutoff; for
    close-to-close strategies (this is what TSMOM is) the join is exact.
    """
    ohlc = fetch_fx(pair)
    if pair not in _FRED_BASE.values():
        # No FRED match (e.g., XAUUSD); return OHLC-only.
        return ohlc
    fred = fetch_fred_fx(pair)
    cutoff = ohlc["ts"].max()
    tail = fred[fred["ts"] > cutoff].copy()
    if tail.empty:
        return ohlc
    combined = pd.concat([ohlc, tail], ignore_index=True)
    combined = combined.sort_values("ts").reset_index(drop=True)
    return combined


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
