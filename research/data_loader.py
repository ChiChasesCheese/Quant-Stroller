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
SPX_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
FX_BASE = "https://raw.githubusercontent.com/ejtraderLabs/historical-data/main"
# ejtraderLabs FX feed uses MetaTrader-style integer pricing. Each pair has
# its own scale based on the natural-units decimal count:
#  - Most majors (EUR/USD, GBP/USD, ...): quote * 1e5
#  - JPY crosses: quote * 1e3 (one JPY = ~0.0073 USD, so 3 decimals not 5)
#  - XAU/USD: quote * 1e2 (gold trades in $00s/oz, 2 decimals on $1)
# For close-to-close strategies the level scale is invariant under
# pct_change, but we still rescale so a visual sanity check on the parquet
# matches market prices.
FX_SCALE: dict[str, float] = {
    "AUDJPY": 1e3,
    "AUDUSD": 1e5,
    "EURCHF": 1e5,
    "EURGBP": 1e5,
    "EURJPY": 1e3,
    "EURUSD": 1e5,
    "GBPJPY": 1e3,
    "GBPUSD": 1e5,
    "USDCAD": 1e5,
    "USDCHF": 1e5,
    "USDJPY": 1e3,
    "XAUUSD": 1e2,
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


def fetch_spx() -> pd.DataFrame:
    """Daily S&P 500 *index* (close + adjusted close) from SteelCerberus's
    US market-data repo. The series begins 1885-03-20 and is updated through
    the current month, giving full coverage of every regime relevant here
    (2020-21 COVID, 2022 hike-cycle bear, 2023-25).

    The repo publishes one column ``Close`` (price-return) and one column
    ``Adjusted Close`` (total-return: dividends reinvested). We expose the
    *adjusted close* as ``close`` because every strategy in the repo
    computes returns relative to ``close`` and a price-only series would
    bake in a structural negative drift vs holding-period reality.

    OHLC are synthesized as ``close`` because the upstream source is daily
    close-only. This is the same convention used for the coinmetrics feed.
    """
    cache = CACHE_DIR / "SPX.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(SPX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        if "Adjusted Close" not in df.columns or "Date" not in df.columns:
            raise RuntimeError("SteelCerberus SPX CSV schema changed")
        df = df[["Date", "Adjusted Close"]].dropna()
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


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX OHLC from ejtraderLabs/historical-data.

    Supported pairs: AUDJPY, AUDUSD, EURCHF, EURGBP, EURJPY, EURUSD, GBPJPY,
    GBPUSD, USDCAD, USDCHF, USDJPY, XAUUSD. Coverage runs 2012-12 → 2022-03
    (~9.3 years), enough to span 2020-21 COVID and the early-2022 USD rally.
    Prices are scaled by 1e5 in the upstream CSV; we divide back to natural
    units so 1.10 EUR/USD reads as 1.10, not 110000.
    """
    pair = pair.upper()
    if pair not in FX_SCALE:
        raise ValueError(f"unknown FX pair {pair!r}; allowed: {sorted(FX_SCALE)}")
    scale = FX_SCALE[pair]
    cache = CACHE_DIR / f"{pair}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        url = f"{FX_BASE}/{pair}/{pair}d1.csv"
        raw = _http_get(url)
        df = pd.read_csv(io.BytesIO(raw))
        cols_lower = {c.lower(): c for c in df.columns}
        date_col = cols_lower.get("date")
        if date_col is None or not {"open", "high", "low", "close"}.issubset(cols_lower):
            raise RuntimeError(f"ejtraderLabs FX CSV schema changed for {pair}")
        df = df.rename(columns={date_col: "ts"})
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        for c in ("open", "high", "low", "close"):
            df[c] = df[cols_lower[c]].astype(float) / scale
        df["volume"] = 0.0
        df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
        df = df.reset_index(drop=True)
        df.to_parquet(cache)
    return df


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
