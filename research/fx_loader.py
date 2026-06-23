"""Fetch and cache daily FX time series from the Federal Reserve H10 release.

The agent sandbox blocks yfinance / Yahoo / Stooq / Alpha Vantage. The one
free, daily-resolution real-FX source within the ``raw.githubusercontent.com``
allowlist is ``datasets/exchange-rates`` (PDDL licence), which mirrors the
Fed H10 daily FX release back to 1971-01-04.

Quoting convention in the source CSV (per Fed H10):
  All six majors are stored as **foreign currency per USD** (the standard
  Fed convention). E.g. Euro=0.83 in Jan 2018 means 1 USD buys 0.83 EUR.
  Verified by sanity-checking against historical EUR/USD (1.205 in Jan 2018,
  match: 1/0.8299 = 1.205), GBP/USD (1.36 = 1/0.7355), AUD/USD (0.78 =
  1/1.2781), USD/JPY (112.18 directly), USD/CHF (0.97 = 1/1.0290), USD/CAD
  (1.25 directly).

For a long-short FX strategy we want every series to share an interpretation
of "positive return = the asset went up". We normalise all six to **USD per
foreign currency** (i.e., FX/USD), so a positive 1-day return universally
means *the foreign currency strengthened against USD*. Long = own the
foreign currency, short = own USD vs the foreign currency. This requires
inverting every column from the source.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

H10_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"
UA = {"User-Agent": "Mozilla/5.0"}

# country -> symbol after inversion. All Fed H10 columns are FX/USD,
# so every one must be inverted to produce USD/FX.
FX_MAJORS: dict[str, str] = {
    "Euro": "EURUSD",
    "United Kingdom": "GBPUSD",
    "Australia": "AUDUSD",
    "Japan": "JPYUSD",
    "Switzerland": "CHFUSD",
    "Canada": "CADUSD",
}


def fetch_fx_panel(start: str = "2018-01-01") -> pd.DataFrame:
    """Return wide-form daily FX close prices, indexed by date, columns symbols.

    All series are expressed as **USD per foreign currency** (a positive
    daily return = the foreign currency strengthened against USD). NaN
    rows are forward-filled (US holiday gaps in the H10 release); leading
    NaN before each currency's listing date is preserved so downstream
    eligibility gates work correctly.

    The full panel is cached as ``research/data/fx_panel.parquet`` to avoid
    re-pulling on every run. Delete that file to force a refresh.
    """
    cache = CACHE_DIR / "fx_panel.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        req = urllib.request.Request(H10_URL, headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
        long = pd.read_csv(io.BytesIO(raw))
        long["Date"] = pd.to_datetime(long["Date"], utc=True)
        # Wide-form one column per currency.
        wide = long.pivot(index="Date", columns="Country", values="Exchange rate")

        cols: dict[str, pd.Series] = {}
        for country, sym in FX_MAJORS.items():
            if country not in wide.columns:
                raise RuntimeError(f"Country {country!r} missing from H10 dataset")
            cols[sym] = 1.0 / wide[country].astype(float)
        df = pd.DataFrame(cols).sort_index()
        df.to_parquet(cache)

    df = df.loc[df.index >= pd.Timestamp(start, tz="UTC")].copy()
    # Forward-fill weekend / holiday rows up to 5 days so daily-bar
    # strategies don't get phantom NaN returns. Longer gaps preserved.
    df = df.ffill(limit=5)
    return df
