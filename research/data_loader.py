"""Fetch and cache real daily OHLC time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
Four free, redistributable, daily-resolution sources work from inside the
allowlist:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be -- disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``SteelCerberus/us-market-data`` (MIT) for the consolidated S&P 500
    proxy series (Close + Adjusted Close, 1885 -> 2025-12-19) -- the
    longest free US-equity daily series we found inside the allowlist.
  - ``datasets/exchange-rates`` (PDDL, sourced from FRED H.10) for daily
    closing FX rates for 22 currencies, 1971 -> 2026-05-29.

These four cover one US equity index proxy + multiple G10 FX pairs +
the VIX volatility index + several major crypto assets -- enough to run a
traditional-market-anchored validation with crypto cross-checks. SPY /
AAPL OHLC granular bars are still unreachable in this sandbox; that
constraint is recorded under research/meta/.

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
US_EQUITY_URL = (
    "https://raw.githubusercontent.com/SteelCerberus/us-market-data/main/data/us_market_data.csv"
)
FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# All series in the ``datasets/exchange-rates`` repo are already normalized
# to ``CCY per USD`` (FRED H.10 native for JPY/CAD/CHF; pre-inverted from
# the FRED "market convention" for EUR/GBP/AUD/NZD). We verified this on
# Jan-2022 sample values: Euro=0.8857 (= 1/1.129 USD/EUR), UK=0.7424,
# Japan=115.27, Australia=1.3899. So no inversion is needed -- a rising
# series means the USD strengthened against the foreign currency.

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


def fetch_us_equity() -> pd.DataFrame:
    """Daily US equity index proxy: S&P 500 adjusted close from SteelCerberus.

    Returns OHLC bars with O=H=L=C= the adjusted close so close-to-close
    strategies see the right thing. The raw file also exposes a Close
    series (without dividend reinvestment) -- we use Adjusted Close,
    which is the conventional input for momentum / mean-reversion
    research because it removes the dividend-day jump that would
    otherwise contaminate the trailing-return signal.
    """
    cache = CACHE_DIR / "US_EQUITY.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(US_EQUITY_URL)
    df = pd.read_csv(io.BytesIO(raw))
    if "Adjusted Close" not in df.columns:
        raise RuntimeError("Adjusted Close column missing in us_market_data.csv")
    df = df[["Date", "Adjusted Close"]].dropna().copy()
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


def _fx_long_table() -> pd.DataFrame:
    """Load the long-form FRED H.10 daily FX table (cached on first call)."""
    cache = CACHE_DIR / "FX_LONG.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    # columns: Date, Country, Exchange rate
    df["Date"] = pd.to_datetime(df["Date"], utc=True)
    df = df.rename(columns={"Date": "ts", "Exchange rate": "rate"})
    df.to_parquet(cache)
    return df


def fetch_fx(country: str) -> pd.DataFrame:
    """Daily FX bars for a single FRED H.10 country, normalized to CCY-per-USD.

    Args:
        country: one of the values in the `Country` column of the long
            FX table, e.g. ``"Euro"``, ``"Japan"``, ``"United Kingdom"``,
            ``"Switzerland"``, ``"Canada"``, ``"Australia"``.

    The returned bars synthesize O=H=L=C=close, since the FRED H.10
    release reports daily closing rates only. Volume is 0 (unknown).
    """
    long = _fx_long_table()
    sub = long[long["Country"] == country].copy()
    if sub.empty:
        raise ValueError(f"No FX data for country={country!r}")
    sub = sub.sort_values("ts").reset_index(drop=True)
    sub = sub.rename(columns={"rate": "close"})
    sub["open"] = sub["close"]
    sub["high"] = sub["close"]
    sub["low"] = sub["close"]
    sub["volume"] = 0.0
    out = sub[["ts", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
    return out


def slice_window(df: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    """Inclusive slice on the ts column, dates as YYYY-MM-DD UTC."""
    s = pd.Timestamp(start, tz="UTC")
    out = df[df["ts"] >= s]
    if end is not None:
        e = pd.Timestamp(end, tz="UTC")
        out = out[out["ts"] <= e]
    return out.reset_index(drop=True)
