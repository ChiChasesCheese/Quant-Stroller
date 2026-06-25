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
import time
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 60.0, retries: int = 4) -> bytes:
    """GET with exponential backoff. The agent-proxy occasionally returns a
    short ``IncompleteRead`` on large CSVs (the FX panel is ~6 MB); a clean
    retry from scratch reliably succeeds."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return bytes(r.read())
        except Exception as exc:  # retry any transport failure
            last_exc = exc
            if attempt == retries - 1:
                break
            time.sleep(2**attempt)
    raise RuntimeError(f"_http_get({url}) failed after {retries} attempts: {last_exc}")


def fetch_coin(symbol: str) -> pd.DataFrame:
    """Fetch a coinmetrics community-data CSV. Returns OHLC bars (daily, UTC)."""
    cache = CACHE_DIR / f"{symbol}.parquet"
    raw_cache = CACHE_DIR / f"{symbol.lower()}_raw.csv"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        if raw_cache.exists():
            df = pd.read_csv(raw_cache)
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


def fetch_fx_panel(countries: list[str] | None = None) -> pd.DataFrame:
    """Daily FX panel from datasets/exchange-rates (H.10 Fed convention).

    The dataset publishes one row per (Date, Country) with a single
    ``Exchange rate`` column = **units of foreign currency per 1 USD**. So a
    *rising* value means USD strengthened vs that currency. The free-floating
    majors we accept by default come from ``FX_FREE_FLOATING_MAJORS``; pegged
    or heavily managed currencies (HKD, CNY, BRL, INR, ...) are excluded
    because their realized vol grossly understates risk.

    Returns a wide DataFrame indexed by ``ts`` (UTC, daily) with one column
    per country. NaNs are preserved (currencies that joined the panel later,
    like the Euro from 1999, will have leading NaN; the strategy must
    tolerate this).
    """
    cache = CACHE_DIR / "FX_panel.parquet"
    raw_csv = CACHE_DIR / "fx_raw.csv"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        if raw_csv.exists():
            df = pd.read_csv(raw_csv)
        else:
            raw = _http_get(FX_URL)
            df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
        # columns: date, country, exchange_rate
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df["rate"] = pd.to_numeric(df["exchange_rate"], errors="coerce")
        df = df.dropna(subset=["rate"])
        df = df.pivot_table(index="ts", columns="country", values="rate", aggfunc="last")
        df = df.sort_index()
        df.to_parquet(cache)
    if countries is None:
        countries = list(FX_FREE_FLOATING_MAJORS)
    missing = [c for c in countries if c not in df.columns]
    if missing:
        raise RuntimeError(f"FX panel missing requested currencies: {missing}")
    return df[countries].copy()


# Free-floating major currencies for cross-sectional FX work.
# Excluded by design:
#   - China, Hong Kong, Singapore, Taiwan, Thailand, Malaysia: managed pegs.
#   - South Korea: heavily managed historically.
#   - Brazil, India, South Africa, Mexico, Venezuela: EM with structural breaks /
#     hyperinflation episodes that contaminate z-scores.
#   - Denmark: ERM-II hard peg to EUR (mechanically duplicates Euro).
# Switzerland is kept, but the SNB 2011-09-06 -> 2015-01-15 1.20-floor band must
# be excluded by the strategy harness (see SNB_PEG_START/END).
FX_FREE_FLOATING_MAJORS: tuple[str, ...] = (
    "Australia",
    "Canada",
    "Euro",
    "Japan",
    "New Zealand",
    "Norway",
    "Sweden",
    "Switzerland",
    "United Kingdom",
)

# Swiss National Bank 1.20 EUR/CHF floor — artificial zero-vol band that ended
# with the Jan 2015 break. Any FX strategy that touches CHF must blank CHF
# during this window or the SNB regime fakes a perfect mean-revert signal.
SNB_PEG_START = pd.Timestamp("2011-09-06", tz="UTC")
SNB_PEG_END = pd.Timestamp("2015-01-15", tz="UTC")


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
