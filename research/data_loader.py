"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) — crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars).
  - ``datasets/finance-vix`` (PDDL licence) — CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (PDDL licence) — daily Federal Reserve H.10
    foreign exchange reference rates against the US dollar, 22 currencies,
    1971-01-04 → present (EUR from 1999-01-04). This is the canonical
    traditional-market price series available within the allowlist.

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

# Country-label → 3-letter ISO ticker. The upstream dataset uses long
# country names (``"United Kingdom"``, ``"Euro"``) which would make every
# downstream column name verbose. We collapse on this single mapping.
# Codes are foreign currencies expressed in USD per unit (see ``fetch_fx``).
FX_COUNTRY_TO_CODE: dict[str, str] = {
    "Euro": "EUR",
    "Japan": "JPY",
    "United Kingdom": "GBP",
    "Switzerland": "CHF",
    "Canada": "CAD",
    "Australia": "AUD",
    "New Zealand": "NZD",
    "Sweden": "SEK",
    "Norway": "NOK",
    "Denmark": "DKK",
    "Mexico": "MXN",
    "South Africa": "ZAR",
    "Brazil": "BRL",
    "South Korea": "KRW",
    "Singapore": "SGD",
    "India": "INR",
    "Thailand": "THB",
    "Malaysia": "MYR",
    "China": "CNY",
    "Hong Kong": "HKD",
    "Taiwan": "TWD",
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
    """Daily CBOE VIX OHLC from datasets/finance-vix.

    Upstream historically published dates as ``MM/DD/YYYY`` but as of
    2025 the file switched to ISO ``YYYY-MM-DD``. We use pandas'
    flexible parser to handle both, so a cache regenerated under the
    new format will not collide with an old one.
    """
    cache = CACHE_DIR / "VIX.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        raw = _http_get(VIX_URL)
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "open", "high", "low", "close"]].copy()
        df["volume"] = 0.0
        df = df.sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    return df


def fetch_fx(codes: list[str] | None = None) -> pd.DataFrame:
    """Daily USD-base FX rates from the FRB H.10 mirror at datasets/exchange-rates.

    Returns a *wide* close panel: columns are 3-letter currency codes,
    values are ``USD per unit of foreign currency`` (i.e. EUR ~ 1.10,
    JPY ~ 0.0067). Inverted from the upstream which is reported as
    foreign-per-USD (EUR ~ 0.91, JPY ~ 149). The inverted convention
    means ``close.pct_change()`` is the FX's USD-denominated return —
    the natural alpha for a USD-base investor.

    Args:
        codes: subset of ISO codes to return. ``None`` returns all 22.
            Available: see ``FX_COUNTRY_TO_CODE.values()``.

    Returns:
        DataFrame with a ``ts`` column (UTC) and one column per currency,
        sorted ascending, NaNs preserved where the upstream didn't report
        a rate (early EUR pre-1999, scattered holidays).
    """
    cache = CACHE_DIR / "FX.parquet"
    if cache.exists():
        wide = pd.read_parquet(cache)
    else:
        raw = _http_get(FX_URL)
        long = pd.read_csv(io.BytesIO(raw))
        long.columns = [c.strip().lower().replace(" ", "_") for c in long.columns]
        # Upstream schema:  Date | Country | Exchange rate
        long = long.rename(columns={"exchange_rate": "rate", "country": "country", "date": "date"})
        long["code"] = long["country"].map(FX_COUNTRY_TO_CODE)
        long = long.dropna(subset=["code"])
        long["rate"] = pd.to_numeric(long["rate"], errors="coerce")
        long = long.dropna(subset=["rate"])
        long = long[long["rate"] > 0]
        long["ts"] = pd.to_datetime(long["date"], utc=True)
        # Invert: USD per unit of FX.
        long["close"] = 1.0 / long["rate"]
        wide = long.pivot_table(index="ts", columns="code", values="close", aggfunc="first")
        wide = wide.sort_index().reset_index()
        wide.to_parquet(cache)
    if codes is not None:
        keep = [c for c in codes if c in wide.columns]
        wide = wide[["ts", *keep]]
    return wide


def fx_bars(code: str) -> pd.DataFrame:
    """Per-currency ``[ts, open, high, low, close, volume]`` bars frame,
    matching the repo's DataSource contract. The H.10 series is daily
    *reference* mid, so OHLC = close and volume = 0 — fine for daily
    close-to-close strategies which is what this codebase backtests."""
    wide = fetch_fx([code])
    if code not in wide.columns:
        raise ValueError(f"FX code {code!r} not found in dataset")
    s = wide[["ts", code]].dropna().rename(columns={code: "close"})
    s["open"] = s["close"]
    s["high"] = s["close"]
    s["low"] = s["close"]
    s["volume"] = 0.0
    return s[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
