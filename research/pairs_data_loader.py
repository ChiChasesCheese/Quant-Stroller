"""Data loaders for the pairs-trade research, sandbox-friendly.

The sandbox running this agent allows outbound HTTPS only to
``raw.githubusercontent.com``. We therefore pull from three GitHub-hosted
public datasets:

  - ``QuantConnect/Lean`` (Apache-2.0) — daily US-equity OHLC+volume zips
    for SPY (1998-01→2021-03), QQQ (1999-03→2021-03), IWM (2000-05→2021-03),
    AAPL (1998-01→2021-03). Prices are stored as ``int(1e-4 * USD)``;
    we divide by 10000 to get dollars. This gives a 23-year window
    that covers the dot-com bust, 2008 GFC, 2018 vol shock, and 2020 COVID,
    although it ends in March 2021 (so the 2022 rate-shock regime is
    *not* covered by the equity side — see the FX loader below).
  - ``datasets/exchange-rates`` (PDDL, sourced from US Federal Reserve
    daily H.10) — daily exchange rates against USD for 23 currencies
    from 1971 through 2026-05. We extract EUR, GBP, JPY, CHF, CAD. Note:
    the Fed publishes the rate as ``foreign per USD`` for most currencies
    but ``USD per foreign`` for EUR/GBP/AUD/NZD — we normalise to ``USD
    per foreign`` consistently. Close-only (no OHLC) — fine for pair-
    spread strategies whose signal is the daily close cross.
  - ``coinmetrics/data`` (MIT) for BTC and ETH daily reference rates.
    Used only as a robustness check; per the task brief, crypto is not
    allowed to drive accept/reject.

All data is cached under ``research/data/`` after the first fetch.
"""

from __future__ import annotations

import io
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

QC_BASE = "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/equity/usa/daily"
FRED_DAILY_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"

UA = {"User-Agent": "Mozilla/5.0"}

# The ``datasets/exchange-rates`` GitHub mirror reproduces the FRED H.10
# release with all 23 currencies quoted *foreign-per-USD* (verified by
# sampling: 1971 JPY ≈ 357.7 ¥/$, 2026 EUR ≈ 0.86 €/$, 2026 GBP ≈ 0.74 £/$).
# We reciprocate uniformly so every series reads as "USD per 1 unit of
# foreign currency", matching the everyday convention (1 EUR ≈ $1.17,
# 1 GBP ≈ $1.35, 1 JPY ≈ $0.0063). The cointegration model is direction-
# agnostic but a consistent convention makes the research note legible.


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def _parse_qc_zip(payload: bytes) -> pd.DataFrame:
    """QuantConnect Lean daily zip → tidy bars DataFrame.

    Each row is ``YYYYMMDD 00:00,Open,High,Low,Close,Volume`` with prices
    expressed as integer deci-cents (price x 10_000). We divide back to
    dollars and add a UTC-aware ``ts`` column.
    """
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        # Each zip contains exactly one CSV named after the ticker.
        name = zf.namelist()[0]
        raw = zf.read(name)
    df = pd.read_csv(
        io.BytesIO(raw),
        header=None,
        names=["ts", "open", "high", "low", "close", "volume"],
        dtype={
            "open": "float64",
            "high": "float64",
            "low": "float64",
            "close": "float64",
            "volume": "float64",
        },
    )
    df["ts"] = pd.to_datetime(df["ts"], format="%Y%m%d %H:%M", utc=True)
    for col in ("open", "high", "low", "close"):
        df[col] = df[col] / 10000.0  # deci-cents → dollars
    return df.sort_values("ts").reset_index(drop=True)


def fetch_qc_equity(ticker: str) -> pd.DataFrame:
    """Daily OHLC+volume for a QuantConnect-shipped US ETF / stock.

    Supports: SPY, QQQ, IWM, AAPL. Other tickers will raise on the HTTP
    fetch (404).
    """
    ticker_l = ticker.lower()
    cache = CACHE_DIR / f"qc_{ticker_l}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{QC_BASE}/{ticker_l}.zip"
    payload = _http_get(url)
    df = _parse_qc_zip(payload)
    df.to_parquet(cache)
    return df


def fetch_fred_fx(country: str) -> pd.DataFrame:
    """Daily USD/foreign exchange rate from the Fed H.10 release.

    Returns a frame with columns ``[ts, close]``, where ``close`` is
    "USD per 1 unit of <country>'s currency" so that an upward move
    means the foreign currency strengthened against the dollar.

    ``country`` must match the ``Country`` column in the source CSV
    exactly (e.g. ``"Euro"``, ``"United Kingdom"``, ``"Japan"``).

    The Fed marks holidays / closed days with empty cells; we drop
    them. Synthesised OHLC mirrors close (no intraday in Fed data) so
    the same loader can feed engines that expect an OHLC frame.
    """
    cache = CACHE_DIR / f"fred_{country.replace(' ', '_').lower()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    # Fetch the full multi-currency CSV the first time; subsequent
    # countries will re-parse from the cached raw blob to avoid
    # re-downloading 25 MB per call.
    raw_cache = CACHE_DIR / "_fred_daily.csv"
    if raw_cache.exists():
        raw = raw_cache.read_bytes()
    else:
        raw = _http_get(FRED_DAILY_URL)
        raw_cache.write_bytes(raw)

    full = pd.read_csv(io.BytesIO(raw))
    df = full[full["Country"] == country].copy()
    if df.empty:
        raise ValueError(f"unknown FRED country: {country!r}")
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df["close"] = pd.to_numeric(df["Exchange rate"], errors="coerce")
    df = df.dropna(subset=["close"]).copy()
    # Reciprocate to "USD per 1 foreign" — see module-level note.
    df["close"] = 1.0 / df["close"]
    # Synthesised OHLC from the single daily close — no intra-day in Fed data.
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_coinmetrics(symbol: str) -> pd.DataFrame:
    """Daily reference rate close for a coinmetrics-supported coin (e.g. btc, eth).

    The strategy treats the reference rate as close-only; OHLC is
    synthesised. Crypto is used in this research only as a robustness
    cross-check — never to satisfy the accept criteria, per task brief.
    """
    cache = CACHE_DIR / f"cm_{symbol.lower()}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{COINMETRICS_BASE}/{symbol.lower()}.csv"
    raw = _http_get(url)
    df = pd.read_csv(io.BytesIO(raw))
    ts_col = "time" if "time" in df.columns else "Time"
    if "PriceUSD" not in df.columns:
        raise RuntimeError(f"PriceUSD missing from coinmetrics CSV for {symbol}")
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


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive UTC slice on the ``ts`` column. Dates in ``YYYY-MM-DD``."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)


def align_close_pair(
    df_a: pd.DataFrame, df_b: pd.DataFrame
) -> tuple[pd.Series, pd.Series, pd.DatetimeIndex]:
    """Inner-join two bars frames on ``ts`` and return the close series.

    Both frames are expected to have ``[ts, close]`` columns. Returns
    aligned ``close_a``, ``close_b``, and the shared DatetimeIndex —
    the strategy is index-agnostic but the backtest harness needs the
    index for plotting / regime tagging.
    """
    a = df_a[["ts", "close"]].rename(columns={"close": "a"})
    b = df_b[["ts", "close"]].rename(columns={"close": "b"})
    merged = pd.merge(a, b, on="ts", how="inner").sort_values("ts")
    merged = merged.reset_index(drop=True)
    return (
        merged["a"].astype(float).reset_index(drop=True),
        merged["b"].astype(float).reset_index(drop=True),
        pd.DatetimeIndex(merged["ts"]),
    )
