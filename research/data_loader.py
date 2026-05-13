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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

# G10 USD pairs (foreign currency name as it appears in the dataset).
# We exclude USD itself (numeraire), Hong Kong (pegged → no information),
# and emerging-markets currencies (different risk regime; would dominate
# cross-sectional dispersion through their idiosyncratic shocks).
FX_G10 = (
    "Euro",
    "United Kingdom",
    "Japan",
    "Switzerland",
    "Canada",
    "Australia",
    "New Zealand",
    "Sweden",
    "Norway",
)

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


def fetch_fx_panel(countries: tuple[str, ...] = FX_G10) -> pd.DataFrame:
    """Daily FX panel from datasets/exchange-rates (PDDL licence).

    The source CSV stores rates as **foreign currency per 1 USD** (the
    central-bank "noon-rate" convention). We invert to **USD per 1 unit of
    foreign currency**, which is the natural "price" of holding that
    currency from a USD-funded portfolio's perspective. A rising series
    therefore means the foreign currency is appreciating vs USD, i.e. a
    long position would profit.

    Returns:
        Wide DataFrame indexed by tz-aware UTC ``ts``, columns are country
        names from ``FX_G10``, values are USD-per-foreign-unit prices.
        NaNs are preserved where a country has no quote on a given date.
    """
    cache = CACHE_DIR / "fx_panel.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        wide = pd.read_csv(io.BytesIO(raw))
        wide["Date"] = pd.to_datetime(wide["Date"], utc=True)
        # Wide pivot: ts by country. Drop any country not in the dataset.
        panel = wide.pivot_table(
            index="Date", columns="Country", values="Exchange rate", aggfunc="first"
        ).sort_index()
        # Invert foreign-per-USD → USD-per-foreign. Zero / negative rates
        # would create nonsense; the dataset has none for G10 but be defensive.
        panel = panel.where(panel > 0)
        panel = 1.0 / panel
        df = panel
        df.to_parquet(cache)
    cols = [c for c in countries if c in df.columns]
    out = df[cols].copy()
    out.index.name = "ts"
    return out


def slice_panel(panel: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive ts-index slice on a wide panel; preserves columns."""
    s = pd.Timestamp(start, tz="UTC")
    out = panel[panel.index >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out.index <= e]
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
