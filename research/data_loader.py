"""Fetch and cache real daily price series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from
inside this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) for daily FX rates against
    USD, derived from the US Federal Reserve H.10 release. Coverage
    starts 1971-01-04 for the legacy G10 currencies and 1999-01-04 for
    the Euro. Daily granularity, close-only quote (the H.10 release is a
    single noon-NY benchmark). Countries available include Australia,
    Canada, Switzerland, Euro Area, UK, Japan, Sweden, Norway, NZ.

Together these cover the **traditional-market** universe (FX) plus VIX
plus crypto — enough to honour the agent brief's "primary validation
on traditional markets" rule.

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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

# datasets/exchange-rates quotes FOREIGN currency per USD (e.g. "Japan = 110"
# means 1 USD = 110 JPY). Country -> conventional FX pair label we use in
# research notes. Quotes are FX_PER_USD: rising = USD strengthening.
FX_COUNTRIES = {
    "AUD/USD": "Australia",
    "CAD/USD": "Canada",
    "CHF/USD": "Switzerland",
    "EUR/USD": "Euro",
    "GBP/USD": "United Kingdom",
    "JPY/USD": "Japan",
    "NZD/USD": "New Zealand",
    "NOK/USD": "Norway",
    "SEK/USD": "Sweden",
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


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


def _fetch_all_fx() -> pd.DataFrame:
    """Fetch the full datasets/exchange-rates CSV once and cache long-form.

    The cached parquet is a long-form ``[ts, country, rate]`` frame so
    individual currency extraction is cheap and the file is only ~3-4 MB.
    """
    cache = CACHE_DIR / "exchange-rates-daily.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["ts", "country", "rate"]
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.dropna(subset=["rate"])
    df = df.sort_values(["country", "ts"]).reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(pair: str) -> pd.DataFrame:
    """Daily FX rate for a labelled pair. Returns OHLC bars (close-only fill).

    Args:
        pair: pair label, e.g. ``"AUD/USD"``. Must be a key in
            ``FX_COUNTRIES``. We always **invert** the H.10 quote so the
            resulting series is ``USD_per_FOREIGN`` regardless of how
            the pair is labelled — that is, a rising series means the
            **base** currency (left of the slash) is strengthening, which
            matches the FX market convention for ``AUD/USD``,
            ``EUR/USD``, etc.

    Returns:
        DataFrame with columns ``[ts, open, high, low, close, volume]``,
        ``close`` populated, OHL = close, ``volume = 0``.
    """
    if pair not in FX_COUNTRIES:
        raise KeyError(f"unknown FX pair: {pair!r}. Available: {sorted(FX_COUNTRIES)}")
    country = FX_COUNTRIES[pair]
    all_fx = _fetch_all_fx()
    df = all_fx[all_fx["country"] == country].copy()
    if df.empty:
        raise RuntimeError(f"no rows in exchange-rates for country={country!r}")
    # H.10 quote is FX_PER_USD; invert to USD_PER_FX so the labelled
    # pair (e.g. AUD/USD) has the conventional meaning.
    df["close"] = 1.0 / df["rate"].astype(float)
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    return df.reset_index(drop=True)


def fx_pair_panel(pairs: list[str], start: str, end: str | None = None) -> pd.DataFrame:
    """Aligned daily close panel for the requested FX pairs.

    Forward-fills weekends/holidays to a unified business-day calendar so
    rolling windows on different pairs see the same number of bars.
    """
    frames = []
    for p in pairs:
        df = fetch_fx(p)
        df = slice_window(df, start, end)
        frames.append(df.set_index("ts")["close"].rename(p))
    panel = pd.concat(frames, axis=1)
    # Use business-day re-index so weekend NaNs are explicit; ffill within
    # each pair to handle scattered holidays.
    bdays = pd.bdate_range(panel.index.min(), panel.index.max(), tz="UTC")
    return panel.reindex(bdays).ffill().dropna(how="any")
