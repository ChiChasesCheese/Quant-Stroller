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

import numpy as np
import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

COINMETRICS_BASE = "https://raw.githubusercontent.com/coinmetrics/data/master/csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"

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


# ---------------------------------------------------------------------------
# Equity OHLC loaders. These were added in the 2026-05-08 round to support
# pairs-trading / cointegration validation on traditional markets.
#
# Two sources, picked because they're the only equity OHLC mirrors visible
# from inside the agent sandbox's `raw.githubusercontent.com` allowlist:
#
#   1. QuantConnect Lean Data zips: SPY/QQQ/AAPL/IWM, 1998-01-02 -> 2021-03-31.
#      Format: zipped CSV, one row per day, prices in 1/10000 dollars.
#      Lean's raw price is *un-adjusted* for splits or dividends. For pairs
#      trading on contemporaneous legs (no split overlap), this is fine
#      because un-adjusted close mismatches affect both legs the same way
#      and are absorbed by the rolling beta. For absolute-return testing
#      it would be a red flag — disclosed in research notes.
#
#   2. kishoreramakrishnan-ds AAPL CSV: 2019-08-16 -> 2024-08-15. Yahoo CSV
#      with adjusted close included (which we use to compute the *adjusted*
#      OHLC). Used to extend AAPL coverage past Lean's 2021 cutoff so the
#      post-2022 rate-hike regime can be tested.
# ---------------------------------------------------------------------------

LEAN_BASE = "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data/equity/usa/daily"
KISHORE_AAPL_URL = (
    "https://raw.githubusercontent.com/"
    "kishoreramakrishnan-ds/stock-market-analysis-aapl/main/AAPL.csv"
)


def _detect_splits(df: pd.DataFrame, ret_threshold: float = -0.18) -> list[int]:
    """Heuristic: a stock split is a single-day return below ``ret_threshold``
    where the intra-day range is *small* (< 2 % of the previous close).

    Earnings misses also produce -20 % to -50 % moves, but they have a wide
    intra-day range driven by news flow. Splits are administrative — open
    sits right where prev_close * split_factor would put it, and the intra-
    day swing reflects ordinary trading on the post-split price level.

    The 2 % range cutoff is empirically the sharpest separator on the
    Lean SPY/QQQ/IWM/AAPL/GOOG sample: AAPL 2014 split has range/prev=0.003,
    AAPL 2000-09-29 earnings miss has range/prev=0.111.
    """
    out: list[int] = []
    close = df["close"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    n = len(close)
    for i in range(1, n):
        prev = close[i - 1]
        if prev <= 0:
            continue
        ret = (close[i] - prev) / prev
        if ret >= ret_threshold:
            continue
        # Range as a fraction of prev close. < 2 % == split-day calmness.
        rng = (high[i] - low[i]) / prev
        if rng < 0.02:
            out.append(i)
    return out


# Known split / data-discontinuity dates per Lean ticker.
# Real splits land at clean ratios (2:1, 7:1, 4:1, 3:1, ...); Lean also has
# a few non-split *data discontinuities* (QQQQ→QQQ rebrand 2011, the QQQ
# 2000-03-20 unit-of-quote change). We list dates only — the factor used
# is the observed price ratio close[d] / close[d-1], which works for
# clean splits and for the Lean-specific discontinuities equally.
#
# The auto-detector below catches additional split-like drops by their
# narrow intra-day range; the hardcoded list overrides it for cases where
# the post-split day had a wide intra-day swing (AAPL 2000, 2005).
KNOWN_SPLIT_DATES: dict[str, list[str]] = {
    "spy": [],
    "qqq": [
        "2000-03-20",  # Lean unit-of-quote change (NDX/40 -> shares)
        "2011-03-23",  # QQQQ -> QQQ ticker rebrand discontinuity
    ],
    "iwm": [
        "2005-06-09",  # 2:1
    ],
    "aapl": [
        "2000-06-21",  # 2:1
        "2005-02-28",  # 2:1
        "2014-06-09",  # 7:1
        "2020-08-31",  # 4:1
    ],
    "goog": [
        "2014-04-03",  # GOOGL Class-C spin-off
    ],
    "googl": [],
    "fb": [],
    "bac": [
        "2004-08-30",  # 2:1
    ],
    "eem": [
        "2003-04-11",  # Lean unit change (early days of EEM)
        "2005-06-09",  # 3:1
        "2008-07-24",  # 3:1
    ],
}


def _apply_known_splits(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Forward-adjust prices for hardcoded split / discontinuity dates.

    For each date d in ``KNOWN_SPLIT_DATES[ticker]``, multiply all bars
    strictly before d by ``close[d] / close[d-1]``. Using the *observed*
    ratio rather than a theoretical clean ratio (1/2, 1/7, ...) handles
    both real splits and Lean-mirror data quirks uniformly, and absorbs
    any small numeric mismatch between Lean's value and the true clean
    fraction.
    """
    dates = KNOWN_SPLIT_DATES.get(ticker.lower(), [])
    if not dates:
        return df
    out = df.copy().reset_index(drop=True)
    factor = np.ones(len(out))
    for date_str in dates:
        ts_target = pd.Timestamp(date_str, tz="UTC")
        match = out.index[out["ts"] >= ts_target]
        if match.empty:
            continue
        idx = int(match.min())
        if idx < 1:
            continue
        ratio = float(out["close"].iloc[idx]) / float(out["close"].iloc[idx - 1])
        factor[:idx] *= ratio
    for col in ("open", "high", "low", "close"):
        out[col] = out[col].to_numpy() * factor
    return out


def _adjust_for_splits(df: pd.DataFrame) -> pd.DataFrame:
    """Forward-adjust OHLC for splits detected by ``_detect_splits``.

    For each split bar i, all bars strictly before i are multiplied by
    ``close[i] / close[i-1]`` so the post-split level connects smoothly
    to the (now scaled-down) pre-split history. This is the standard
    yfinance / Yahoo "adjusted close" convention applied to all four
    OHLC columns.

    Idempotent: re-running on already-adjusted data is a no-op (the
    return at each split bar will then be ~50 % but the open/close
    ranges no longer match — but since we already adjusted once, the
    split-day intra-day range relative to the *adjusted* prev_close
    will still be small if the data was truly a split. So in practice
    we run it once and cache. Caller should adjust *before* writing
    the parquet cache.)
    """
    splits = _detect_splits(df)
    if not splits:
        return df
    out = df.copy().reset_index(drop=True)
    factor = np.ones(len(out))
    for i in splits:
        ratio = float(out["close"].iloc[i]) / float(out["close"].iloc[i - 1])
        factor[:i] *= ratio
    for col in ("open", "high", "low", "close"):
        out[col] = out[col].to_numpy() * factor
    return out


def fetch_lean_daily(ticker: str, split_adjust: bool = True) -> pd.DataFrame:
    """Fetch a Lean daily OHLC zip for a US equity ticker (lower-case).

    Returns the canonical bars DataFrame (UTC ts, open/high/low/close/volume).
    Coverage: roughly 1998 -> 2021-03-31 for SPY, QQQ, AAPL, IWM, GOOG.

    Args:
        ticker: lower-case US ticker.
        split_adjust: when True (default), runs the heuristic split detector
            and forward-adjusts OHLC. Lean stores raw un-adjusted prices,
            which is fatal for relative-value strategies because each
            split creates an artificial 50% spread shock. Set to False
            only if you want to inspect the raw Lean data.
    """
    import zipfile

    cache_name = f"lean_{ticker.lower()}{'_adj' if split_adjust else '_raw'}.parquet"
    cache = CACHE_DIR / cache_name
    if cache.exists():
        return pd.read_parquet(cache)
    url = f"{LEAN_BASE}/{ticker.lower()}.zip"
    raw = _http_get(url, timeout=60.0)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".csv")]
        if not names:
            raise RuntimeError(f"no CSV inside {url}")
        with zf.open(names[0]) as fh:
            df = pd.read_csv(
                fh,
                header=None,
                names=["dt", "open", "high", "low", "close", "volume"],
            )
    # Lean datetime: "YYYYMMDD HH:MM" with HH:MM = 00:00 for daily bars.
    df["ts"] = pd.to_datetime(df["dt"].str.slice(0, 8), format="%Y%m%d", utc=True)
    # Lean prices are in 1/10000 dollars; scale.
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float) / 10_000.0
    df["volume"] = df["volume"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume"]].sort_values("ts")
    df = df.reset_index(drop=True)
    if split_adjust:
        # Hardcoded known splits first (highest authority, ticker-specific),
        # then a heuristic sweep to pick up any remaining tiny-range drops
        # that a future ticker addition might present.
        df = _apply_known_splits(df, ticker)
        df = _adjust_for_splits(df)
    df.to_parquet(cache)
    return df


def fetch_kishore_aapl() -> pd.DataFrame:
    """AAPL daily OHLC 2019-08-16 -> 2024-08-15 with split-adjusted prices.

    Yahoo CSV format: ``Date,Open,High,Low,Close,Adj Close,Volume``. We
    rescale OHLC to the adjusted-close scale (multiply each by Adj/Close)
    so a strategy reading ``close`` sees split-adjusted continuous data.
    """
    cache = CACHE_DIR / "kishore_aapl.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(KISHORE_AAPL_URL, timeout=60.0)
    df = pd.read_csv(io.BytesIO(raw))
    df["ts"] = pd.to_datetime(df["Date"], utc=True)
    factor = (df["Adj Close"] / df["Close"]).astype(float)
    out = pd.DataFrame(
        {
            "ts": df["ts"],
            "open": df["Open"].astype(float) * factor,
            "high": df["High"].astype(float) * factor,
            "low": df["Low"].astype(float) * factor,
            "close": df["Adj Close"].astype(float),
            "volume": df["Volume"].astype(float),
        }
    )
    out = out.sort_values("ts").reset_index(drop=True)
    out.to_parquet(cache)
    return out


def align_pair(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Inner-join two bars frames on `ts` and return the aligned legs.

    Necessary when the two legs cover slightly different calendars
    (e.g. one ETF's first trade is later, one CSV has more recent end).
    Both outputs have the same length and identical `ts` column.
    """
    a = bars_a.set_index("ts")
    b = bars_b.set_index("ts")
    common = a.index.intersection(b.index)
    a2 = a.loc[common].reset_index()
    b2 = b.loc[common].reset_index()
    return a2, b2
