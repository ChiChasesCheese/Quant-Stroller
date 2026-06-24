"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The redistributable, daily-resolution sources that work from inside this
allowlist:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) for daily H.10 / G.5 Federal
    Reserve nominal FX rates against the US dollar, going back to 1971.
    Coverage: 22 country lines with continuous data on every business day.

These files cover at least 2018→present (FX back to 1971), which exceeds
the 5-year horizon the task requires.

Files are cached under ``research/data/<symbol>.parquet`` so subsequent runs
do not re-pull. To force a re-pull, delete the parquet file.

FX quoting convention normalization
-----------------------------------
The Fed quotes ``Euro``, ``United Kingdom``, ``Australia`` and
``New Zealand`` as US dollars per unit of foreign currency; everything
else as foreign-currency units per US dollar. To run a long-only
TSMOM-style strategy where "price up" == "this currency appreciates vs
USD", we invert the second group so the synthetic close is uniformly
``USD per 1 unit of foreign currency``.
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
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# Fed quoting convention. The H.10 series quotes these four pairs as USD per
# 1 unit of foreign currency:
FX_USD_PER_FX = frozenset({"Euro", "United Kingdom", "Australia", "New Zealand"})
# Everything else is quoted as units of foreign currency per USD and must be
# inverted to get USD per FX unit.

# Mapping from the country-label-as-it-appears-in-the-CSV to a 3-letter ticker
# used as DataFrame columns by the strategy harness.
FX_TICKERS: dict[str, str] = {
    "Euro": "EUR",
    "United Kingdom": "GBP",
    "Australia": "AUD",
    "New Zealand": "NZD",
    "Japan": "JPY",
    "Canada": "CAD",
    "Switzerland": "CHF",
    "Sweden": "SEK",
    "Norway": "NOK",
    "Denmark": "DKK",
    "Singapore": "SGD",
}

UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 60.0, attempts: int = 3) -> bytes:
    """Fetch with retry. Some big CSVs (Fed FX 7+ MB) intermittently truncate
    over the agent proxy — a fresh CONNECT usually completes the second try.
    """
    last_exc: Exception | None = None
    for _ in range(attempts):
        req = urllib.request.Request(url, headers=UA)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return bytes(r.read())
        except Exception as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def fetch_coin(symbol: str) -> pd.DataFrame:
    """Fetch a coinmetrics community-data CSV. Returns OHLC bars (daily, UTC)."""
    cache = CACHE_DIR / f"{symbol}.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        url = f"{COINMETRICS_BASE}/{symbol.lower()}.csv"
        # Use the retry-aware helper — these CSVs can be 2-15 MB and the
        # agent proxy occasionally truncates very large streams.
        raw = _http_get(url, attempts=4, timeout=90.0)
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


def fetch_fx_panel(
    countries: list[str] | None = None,
) -> pd.DataFrame:
    """Daily FX rates from Fed H.10 / G.5 (datasets/exchange-rates).

    Returns a wide ``ts x ticker`` frame of USD-per-FX-unit prices ("you'd get
    this many USD for 1 unit of the foreign currency today"). Tickers are
    3-letter ISO-style codes (EUR, JPY, GBP, ...).

    Caching: a single combined parquet, ``research/data/FX.parquet``,
    holds the full wide panel for the requested universe — re-pull by
    deleting the file.
    """
    countries = countries or list(FX_TICKERS.keys())
    missing = [c for c in countries if c not in FX_TICKERS]
    if missing:
        raise ValueError(f"Unknown FX country labels: {missing}")

    cache = CACHE_DIR / "FX.parquet"
    if cache.exists():
        wide = pd.read_parquet(cache)
        tickers = [FX_TICKERS[c] for c in countries]
        present = [t for t in tickers if t in wide.columns]
        if len(present) == len(tickers):
            return wide[tickers].copy()
        # Else fall through to a fresh pull so we get the missing columns.

    # Prefer the on-disk raw CSV if a sibling script already cached the bytes.
    raw_path = CACHE_DIR / "fx_raw.csv"
    if raw_path.exists():
        long_df = pd.read_csv(raw_path)
    else:
        raw = _http_get(FX_URL)
        long_df = pd.read_csv(io.BytesIO(raw))
    long_df["Date"] = pd.to_datetime(long_df["Date"], utc=True)

    parts: list[pd.Series] = []
    for country in countries:
        ticker = FX_TICKERS[country]
        sub = long_df[long_df["Country"] == country][["Date", "Exchange rate"]].copy()
        sub = sub.rename(columns={"Date": "ts", "Exchange rate": ticker}).set_index("ts")
        sub = sub.sort_index()
        sub = sub[~sub.index.duplicated(keep="last")]
        col = sub[ticker].astype(float)
        # Normalize so all columns are USD-per-FX-unit.
        if country not in FX_USD_PER_FX:
            col = 1.0 / col
        parts.append(col)

    wide = pd.concat(parts, axis=1)
    # Forward-fill across the (rare) per-country holidays so each row is
    # comparable across columns. Leading NaNs (before a series starts) are
    # left in place — the TSMOM ``min_valid_history`` gate handles them.
    wide = wide.sort_index().ffill()
    wide.to_parquet(cache)
    return wide


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
