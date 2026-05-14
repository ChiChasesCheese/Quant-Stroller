"""Fetch and cache real daily price time series from public GitHub-hosted datasets.

The sandbox running this agent has *no* outbound network access except to
``raw.githubusercontent.com``, so we cannot use yfinance / ccxt directly.
The free, redistributable, daily-resolution sources that work from inside
this allowlist are:

  - ``coinmetrics/data`` (MIT licence) for crypto reference rates. We pull
    ``PriceUSD`` and synthesize OHLC = close (close-to-close strategies are
    insensitive to intraday OHLC structure on daily bars; a high-frequency
    intraday strategy would not be — disclosed in research notes).
  - ``datasets/finance-vix`` (PDDL licence) for the CBOE VIX daily OHLC.
  - ``datasets/exchange-rates`` (FRB H.10, ODC-PDDL) for 22 daily FX cross
    rates against USD through ~2 days lag. **This is the primary traditional-
    market validation source for pairs trading on currency crosses.**
  - ``FarhanAli97/<TICKER>`` repos for US single-name equity daily OHLC,
    covering 1980 to 2024-11-29 for AAPL/MSFT/AMZN/NVDA/GOOG/META etc. Used
    as the *equity* traditional-market validation set; SPY / QQQ / sector
    ETFs are still not reachable through the allowlist.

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

# Single-name US equity OHLC, FarhanAli97 mirror — covers 1980-2024-11-29.
EQUITY_URLS: dict[str, str] = {
    "AAPL": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Apple-AAPL-Stock-Data-1980-to-December-2024/main/"
        "Apple%20(AAPL)%20From%201980%20To%20Dec-2024.csv"
    ),
    "MSFT": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Microsoft-MSFT-Stock-Data-1986-to-December-2024/main/"
        "Microsoft%20(MSFT)%20From%201986%20To%20Dec-2024.csv"
    ),
    "AMZN": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Amazon-AMZN-Stock-Data-1997-to-December-2024/main/"
        "Amazon%20(AMZN)%20From%201997%20To%20Dec-2024.csv"
    ),
    "NVDA": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "NVIDIA-NVDA-Stock-Data-1999-to-December-2024/main/"
        "NVIDIA%20(NVDA)%20From%201999%20To%20Dec-2024.csv"
    ),
    "GOOG": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "GOOGLE-GOOG-From-Aug-2004-To-Nov-2024/main/"
        "GOOGLE%20(GOOG)%20From%20Aug-2004%20To%20Nov-2024.csv"
    ),
    "META": (
        "https://raw.githubusercontent.com/FarhanAli97/"
        "Meta-Platforms-META-Stock-Data-2012-to-December-2024/main/"
        "META%20From%202012%20To%20Dec-2024.csv"
    ),
}

# FRB H.10 country labels in datasets/exchange-rates. Quote convention is
# units of FOREIGN per USD; for pairs trading on the spread (which is
# invariant to sign / reciprocal of either leg's quotation), we use the
# FRB values as-is.
FX_COUNTRIES: dict[str, str] = {
    "EUR": "Euro",
    "GBP": "United Kingdom",
    "JPY": "Japan",
    "AUD": "Australia",
    "NZD": "New Zealand",
    "CAD": "Canada",
    "CHF": "Switzerland",
    "SEK": "Sweden",
    "NOK": "Norway",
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


def fetch_equity(ticker: str) -> pd.DataFrame:
    """Daily US equity OHLC from the FarhanAli97 GitHub mirror.

    Returns bars in the project schema: ``ts, open, high, low, close, volume``
    (UTC, sorted ascending). Covers ~1980 → 2024-11-29 depending on ticker.
    """
    ticker = ticker.upper()
    if ticker not in EQUITY_URLS:
        raise KeyError(f"unknown equity ticker {ticker}; have {list(EQUITY_URLS)}")
    cache = CACHE_DIR / f"{ticker}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(EQUITY_URLS[ticker])
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    date_col = next(c for c in ("Date", "date") if c in df.columns)
    rename_map = {
        date_col: "ts",
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
    # FarhanAli97 dates are tz-aware ISO strings ("2024-11-29 00:00:00-05:00");
    # ``utc=True`` normalizes everything to UTC.
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if "volume" not in df.columns:
        df["volume"] = 0.0
    df = df[["ts", "open", "high", "low", "close", "volume"]]
    df = df.dropna(subset=["close"]).sort_values("ts").reset_index(drop=True)
    df.to_parquet(cache)
    return df


def fetch_fx(currency_code: str) -> pd.DataFrame:
    """Daily FRB H.10 cross rate vs. USD for the given ISO currency code.

    Source ``datasets/exchange-rates``. The dataset is one long table with
    a ``Country`` discriminator; we filter to the requested currency and
    synthesize OHLC = close (FRB only publishes EOD reference rates).
    Currency codes: ``EUR, GBP, JPY, AUD, NZD, CAD, CHF, SEK, NOK``.
    """
    code = currency_code.upper()
    if code not in FX_COUNTRIES:
        raise KeyError(f"unknown currency code {code}; have {list(FX_COUNTRIES)}")
    cache = CACHE_DIR / f"FX_{code}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    country = FX_COUNTRIES[code]
    df = df[df["Country"] == country].copy()
    if df.empty:
        raise RuntimeError(f"no rows in FRB exchange-rates for {country!r}")
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    df["close"] = pd.to_numeric(df["Exchange rate"], errors="coerce")
    df = df.dropna(subset=["close"])
    df["open"] = df["close"]
    df["high"] = df["close"]
    df["low"] = df["close"]
    df["volume"] = 0.0
    df = (
        df[["ts", "open", "high", "low", "close", "volume"]]
        .sort_values("ts")
        .reset_index(drop=True)
    )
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


def merge_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    on_business_days: bool = True,
) -> pd.DataFrame:
    """Inner-join two single-asset bars frames on ``ts`` and pack into the
    two-leg layout PairsTrading expects.

    Output columns: ``ts, open, high, low, close, volume, close_b``. The
    primary leg (A) populates the standard OHLCV columns; the hedge leg
    (B) goes into ``close_b``. Only intersecting trading dates survive —
    crucial because FX dates are weekdays only and equity dates skip US
    holidays; aligning is non-negotiable for a synchronous spread.
    """
    a = bars_a[["ts", "open", "high", "low", "close", "volume"]].copy()
    b = bars_b[["ts", "close"]].rename(columns={"close": "close_b"}).copy()
    out = a.merge(b, on="ts", how="inner")
    if on_business_days:
        # FRB FX series occasionally have NaN gaps for holidays; drop them.
        out = out.dropna(subset=["close", "close_b"]).reset_index(drop=True)
    return out.sort_values("ts").reset_index(drop=True)
