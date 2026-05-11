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

# FRED H.10 daily exchange rates mirrored as a tidied CSV. One row per
# (date, country) with the rate quoted as FOREIGN currency per USD.
FRED_FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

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


# FRED H.10 quotes most majors as foreign-per-USD. Market-standard quotes
# (e.g. EURUSD as USD-per-EUR) are inverted for European / Pacific currencies
# and kept as-is for those denominated in foreign per USD (yen, CAD, CHF).
# Key: market-standard pair name. Value: (FRED country name, invert_flag).
# invert_flag=True means market quote = 1 / FRED value.
_FX_PAIR_MAP: dict[str, tuple[str, bool]] = {
    "EURUSD": ("Euro", True),
    "GBPUSD": ("United Kingdom", True),
    "AUDUSD": ("Australia", True),
    "NZDUSD": ("New Zealand", True),
    "USDJPY": ("Japan", False),
    "USDCAD": ("Canada", False),
    "USDCHF": ("Switzerland", False),
    "USDSEK": ("Sweden", False),
    "USDNOK": ("Norway", False),
    "USDSGD": ("Singapore", False),
}


def fetch_fred_fx_panel(pairs: list[str] | None = None) -> pd.DataFrame:
    """Download FRED H.10 daily FX rates and return a wide close panel.

    Args:
        pairs: list of market-standard FX symbols (e.g. ``"EURUSD"``,
            ``"USDJPY"``). Must be keys of ``_FX_PAIR_MAP``. Default = all.

    Returns:
        DataFrame with a UTC-aware DatetimeIndex named ``ts``, one column per
        requested pair containing the market-standard daily close. Forward-
        filled across the bank-holiday calendar of each currency so the
        index is the union of all dates.

    Caching is per-pair under ``research/data/fred_fx_<PAIR>.parquet``.
    """
    if pairs is None:
        pairs = list(_FX_PAIR_MAP.keys())
    bad = [p for p in pairs if p not in _FX_PAIR_MAP]
    if bad:
        raise ValueError(f"Unknown FX pairs: {bad}. Supported: {list(_FX_PAIR_MAP)}")

    raw: pd.DataFrame | None = None
    cols: dict[str, pd.Series] = {}
    for pair in pairs:
        cache = CACHE_DIR / f"fred_fx_{pair}.parquet"
        if cache.exists():
            sub = pd.read_parquet(cache)
        else:
            if raw is None:
                raw_bytes = _http_get(FRED_FX_URL, timeout=60.0)
                raw = pd.read_csv(io.BytesIO(raw_bytes))
            country, invert = _FX_PAIR_MAP[pair]
            country_df = raw[raw["Country"] == country].copy()
            if country_df.empty:
                raise RuntimeError(f"FRED daily CSV missing country {country!r} (for {pair})")
            country_df["ts"] = pd.to_datetime(country_df["Date"], utc=True)
            rate = country_df["Exchange rate"].astype(float)
            if invert:
                rate = 1.0 / rate
            sub = (
                pd.DataFrame({"ts": country_df["ts"].values, "close": rate.values})
                .dropna()
                .sort_values("ts")
                .reset_index(drop=True)
            )
            sub.to_parquet(cache)
        cols[pair] = sub.set_index("ts")["close"]

    panel = pd.concat(cols, axis=1)
    # Forward-fill so all pairs share the union index. We do not back-fill —
    # the first non-NaN row defines when each pair becomes available.
    panel = panel.sort_index().ffill()
    panel.index.name = "ts"
    return panel


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
