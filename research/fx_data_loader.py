"""Fetch and cache daily FX rates for traditional-market validation.

Why this exists
---------------
The sandbox blocks yfinance, ccxt, Alpaca, and Stooq. The only equity
data source reachable from ``raw.githubusercontent.com`` is short or
toy; FX, however, is well-covered: the Federal Reserve H.10 daily noon
rates dataset is mirrored at ``datasets/exchange-rates`` (PDDL licence),
from 1971-01-04 to the most recent business day.

The raw file's "Exchange rate" column is *foreign currency per USD* for
all 22 series. We invert it so the returned panel is *USD per foreign
currency* — that way a positive return on column "Japan" means the JPY
appreciated vs USD, which is the natural "long JPY" interpretation.

Caching: the parquet is written under ``research/data/fx_panel.parquet``.
Delete the file to force a refresh.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"

# G10 (developed-market) currencies, with USD as the funding leg. These
# are the 9 non-USD G10 entries the FRB H.10 series exposes. Names match
# the "Country" column in the raw CSV exactly.
G10_NON_USD: tuple[str, ...] = (
    "Australia",
    "Canada",
    "Denmark",
    "Euro",
    "Japan",
    "New Zealand",
    "Norway",
    "Sweden",
    "Switzerland",
    "United Kingdom",
)


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    """Plain GET; the only reachable host is raw.githubusercontent.com so
    a default User-Agent is fine."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data: bytes = r.read()
    return data


def load_fx_panel(
    start: str = "2010-01-01",
    end: str | None = None,
    countries: tuple[str, ...] = G10_NON_USD,
    cache: bool = True,
) -> pd.DataFrame:
    """Return a wide (ts by country) close panel of USD-per-foreign-currency.

    Args:
        start: ISO date inclusive. Default 2010-01-01 gives 16+ years.
        end: optional ISO date inclusive. None = latest available.
        countries: subset of the 22 available series to load. Defaults to
            the G10-ex-USD set.
        cache: write/read a parquet cache under research/data/.
    """
    cache_path = CACHE_DIR / "fx_panel_raw.parquet"
    if cache and cache_path.exists():
        raw = pd.read_parquet(cache_path)
    else:
        raw_bytes = _http_get(FX_URL)
        raw = pd.read_csv(io.BytesIO(raw_bytes))
        raw["Date"] = pd.to_datetime(raw["Date"], utc=True)
        if cache:
            raw.to_parquet(cache_path)

    # Wide panel: rows = date (UTC), cols = country, values = local/USD.
    raw = raw.sort_values(["Date", "Country"])
    wide = raw.pivot(index="Date", columns="Country", values="Exchange rate")

    # Restrict to requested countries (drop missing names early so the
    # downstream code raises a clean KeyError if a typo crept in).
    missing = [c for c in countries if c not in wide.columns]
    if missing:
        raise KeyError(f"countries not in dataset: {missing}")
    wide = wide[list(countries)]

    # Convert "foreign per USD" to "USD per foreign" so positive returns
    # correspond to foreign-currency appreciation against USD.
    panel = 1.0 / wide

    # Inclusive date filter.
    panel = panel.loc[pd.Timestamp(start, tz="UTC") :]
    if end is not None:
        panel = panel.loc[: pd.Timestamp(end, tz="UTC")]

    # Coerce to standard float dtype, drop rows where all currencies are
    # NaN (typically US holidays where Fed did not publish), and sort.
    panel = panel.astype(float)
    panel = panel.dropna(how="all")
    return panel.sort_index()


if __name__ == "__main__":
    df = load_fx_panel(start="2010-01-01")
    print("shape:", df.shape)
    print("range:", df.index.min(), "->", df.index.max())
    print(df.tail(3))
