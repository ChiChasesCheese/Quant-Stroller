"""Fetch and cache daily price series for traditional markets.

The agent sandbox only allows outbound HTTP to ``raw.githubusercontent.com``.
We use three open-licence GitHub-hosted datasets that fall within that
allow-list to assemble a multi-asset traditional-market panel:

  - ``willhjw/big_movers/main/SPY Historical Data.csv``
        Daily OHLCV for SPY (S&P 500 ETF), 2000-06-12 → 2025-09-22.
  - ``willhjw/big_movers/main/collected_stocks/{TICKER}.csv``
        Daily OHLCV for individual large-cap US equities. Confirmed
        present (as of this run): AAPL, NVDA, GOOGL, AMZN, META, TSLA,
        NFLX, BAC, MA. Coverage 2000-01-04 → 2026-03-20.
  - ``datasets/exchange-rates/master/data/daily.csv``
        H.10 Federal Reserve daily noon FX fixings, 1971-01-04 →
        2026-05-29. Quoted as "USD per foreign unit" (i.e. EUR=0.86
        means 1 USD = 0.86 EUR); we invert to "foreign per USD" so
        each series behaves as a "long foreign currency" price.

Caching: each per-ticker DataFrame is persisted to
``research/data/{TICKER}.parquet``. Subsequent runs read from cache and
do not re-hit the network.
"""

from __future__ import annotations

import io
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

SPY_URL = "https://raw.githubusercontent.com/willhjw/big_movers/main/SPY%20Historical%20Data.csv"
STOCK_BASE = "https://raw.githubusercontent.com/willhjw/big_movers/main/collected_stocks/"
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

# (Local-currency-name in the H.10 CSV, output column convention).
# Output convention: ``ASSET/USD``-style, i.e. "value of 1 unit of asset
# expressed in USD". This makes "long EUR/USD" semantically a long-foreign
# bet, in line with academic convention.
FX_COUNTRIES = {
    "Euro": "EURUSD",
    "Japan": "USDJPY",  # JPY is conventionally quoted USD per JPY * 100, but
    # the H.10 daily rate IS JPY/USD already (e.g. 159.0).
    "United Kingdom": "GBPUSD",
    "Switzerland": "USDCHF",
    "Canada": "USDCAD",
    "Australia": "AUDUSD",
}

# Currencies where the H.10 quote is "foreign per USD" (e.g. JPY/USD = 159).
# For these we KEEP the raw quote so that "up" means "USD strengthened".
# For "USD per foreign" quotes (e.g. EUR = 0.86), we INVERT so that "up"
# means "foreign currency strengthened". The labels above reflect the
# direction "up = foreign strong" (EURUSD up = EUR strong) where the
# inversion was applied.
H10_INVERTED = {"Euro", "United Kingdom", "Australia"}


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


# ------------------------- equity / ETF ------------------------------


def _parse_big_movers_csv(raw: bytes) -> pd.DataFrame:
    """Both SPY and collected_stocks CSVs share a column shape, although
    column names differ. Normalize to (ts, open, high, low, close, volume).

    SPY format:
        ``DateTime,Open,High,Low,Close,Volume`` with ``DateTime`` like
        ``09/22/2025`` (US m/d/Y).

    collected_stocks format (from sniff):
        leading unnamed dividend col, then
        ``Date,Open,High,Low,Close,Volume`` with ``Date`` like
        ``2000-01-04`` (ISO).
    """
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    # Find the date column
    date_col = next(
        (c for c in df.columns if c.lower() in {"date", "datetime"}),
        None,
    )
    if date_col is None:
        raise RuntimeError(f"no date column found in {list(df.columns)}")
    # Date parsing: try ISO first then US
    ts = pd.to_datetime(df[date_col], errors="coerce", utc=True)
    if ts.isna().mean() > 0.5:
        ts = pd.to_datetime(df[date_col], format="%m/%d/%Y", errors="coerce", utc=True)
    df["ts"] = ts
    rename = {}
    for src in df.columns:
        low = src.lower()
        if low == "open":
            rename[src] = "open"
        elif low == "high":
            rename[src] = "high"
        elif low == "low":
            rename[src] = "low"
        elif low == "close":
            rename[src] = "close"
        elif low == "volume":
            rename[src] = "volume"
    df = df.rename(columns=rename)
    keep = ["ts", "open", "high", "low", "close", "volume"]
    missing = [c for c in keep if c not in df.columns]
    if missing:
        raise RuntimeError(f"big_movers CSV missing columns {missing}")
    df = df[keep].dropna(subset=["ts", "close"]).sort_values("ts").reset_index(drop=True)
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).reset_index(drop=True)
    return df


def fetch_spy() -> pd.DataFrame:
    cache = CACHE_DIR / "SPY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(SPY_URL)
    df = _parse_big_movers_csv(raw)
    df.to_parquet(cache)
    return df


def fetch_stock(ticker: str) -> pd.DataFrame:
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = STOCK_BASE + urllib.parse.quote(f"{ticker}.csv")
    raw = _http_get(url)
    df = _parse_big_movers_csv(raw)
    df.to_parquet(cache)
    return df


# ----------------------------- FX ------------------------------------


def _fx_long_df() -> pd.DataFrame:
    """Cached, long-format Fed H.10 daily fixings."""
    cache = CACHE_DIR / "_fx_long.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce", utc=True)
    df = df.dropna(subset=["Date", "Exchange rate"])
    df.to_parquet(cache)
    return df


def fetch_fx(name: str) -> pd.DataFrame:
    """Fetch one FX pair, returned in our standard bars format.

    The H.10 dataset gives one price per day (the noon rate); we
    synthesize open=high=low=close=that price. A daily mean-of-day rate
    is the right granularity for daily-bar momentum work.
    """
    cache = CACHE_DIR / f"FX_{name}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    if name not in FX_COUNTRIES.values():
        raise ValueError(f"Unknown FX name {name!r}; choose from {list(FX_COUNTRIES.values())}")
    long_df = _fx_long_df()
    # Find the country key for this output name.
    country = next(c for c, label in FX_COUNTRIES.items() if label == name)
    sub = long_df[long_df["Country"] == country][["Date", "Exchange rate"]].copy()
    sub = sub.sort_values("Date").dropna()
    if country in H10_INVERTED:
        sub["px"] = 1.0 / sub["Exchange rate"]
    else:
        sub["px"] = sub["Exchange rate"]
    df = pd.DataFrame(
        {
            "ts": sub["Date"].to_numpy(),
            "open": sub["px"].to_numpy(),
            "high": sub["px"].to_numpy(),
            "low": sub["px"].to_numpy(),
            "close": sub["px"].to_numpy(),
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    df.to_parquet(cache)
    return df


# --------------------- combined wide panel ---------------------------


def build_close_panel(
    tickers: list[str],
    fx_pairs: list[str] | None = None,
    start: str | None = "2018-01-01",
    end: str | None = None,
) -> pd.DataFrame:
    """Assemble a ``(ts by asset)`` close panel for the requested universe.

    Args:
        tickers: equity / ETF tickers (SPY plus anything from
            ``fetch_stock``-supported list).
        fx_pairs: FX output labels (e.g. ``["EURUSD", "USDJPY"]``).
        start, end: inclusive UTC date bounds (ISO strings).

    Returns:
        DataFrame indexed by UTC daily ts with one column per asset.
        We outer-join on dates; NaNs are left as NaN (the strategy
        and engine know how to handle them).
    """
    frames = []
    for t in tickers:
        d = fetch_spy() if t.upper() == "SPY" else fetch_stock(t.upper())
        frames.append(d.set_index("ts")["close"].rename(t.upper()))
    for f in fx_pairs or []:
        d = fetch_fx(f)
        frames.append(d.set_index("ts")["close"].rename(f))
    panel = pd.concat(frames, axis=1).sort_index()
    if start is not None:
        panel = panel.loc[pd.Timestamp(start, tz="UTC") :]
    if end is not None:
        panel = panel.loc[: pd.Timestamp(end, tz="UTC")]
    return panel
