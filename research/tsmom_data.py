"""Data loader for the TSMOM FX backtest.

Sandbox network policy blocks direct yfinance / Stooq / alphavantage etc.
What does pass: ``raw.githubusercontent.com``. The
``datasets/exchange-rates`` repository mirrors the US Federal Reserve H.10
daily noon buying rate series (foreign currency units per USD) for ~30
countries from 1971 to present, refreshed weekly. That dataset is the
backbone of this run.

Convention from the source:
    rate(t, country) = units of <country>'s currency per 1 USD

For TSMOM we want each asset to be quoted such that:

  - "long" the asset = profit if its quote price rises.

So we frame the universe with explicit USD/X *and* X/USD legs. The
long-only strategy then naturally picks whichever direction has positive
trailing momentum. With G10 currencies this gives us a long-or-flat
expression of an inherently two-sided FX TSMOM book.

This module also gives a VIX feed (auxiliary) from the same hub. VIX is
not part of the primary acceptance universe but is useful as a robustness
overlay.
"""

from __future__ import annotations

import urllib.request
from io import BytesIO
from pathlib import Path

import pandas as pd

CACHE = Path(__file__).parent / "_cache"
CACHE.mkdir(exist_ok=True)

FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"


def _fetch(url: str, cache_name: str) -> bytes:
    path = CACHE / cache_name
    if path.exists():
        return path.read_bytes()
    req = urllib.request.Request(url, headers={"User-Agent": "tsmom-research/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data: bytes = resp.read()
    path.write_bytes(data)
    return data


def fx_long_panel(start: str = "1999-01-01") -> pd.DataFrame:
    """Return a long-format DataFrame: columns [date, country, rate]."""
    raw = _fetch(FX_URL, "fx_daily.csv")
    df = pd.read_csv(BytesIO(raw), parse_dates=["Date"])
    df = df.rename(columns={"Date": "date", "Country": "country", "Exchange rate": "rate"})
    df = df[df["date"] >= pd.Timestamp(start)]
    return df.reset_index(drop=True)


def fx_close_panel(
    countries: tuple[str, ...] = (
        "Japan",
        "United Kingdom",
        "Euro",
        "Switzerland",
        "Canada",
        "Australia",
    ),
    start: str = "1999-01-01",
    include_reciprocals: bool = True,
) -> pd.DataFrame:
    """Wide close panel keyed by (date, asset).

    Columns are FX rates. With ``include_reciprocals=True``, both the
    quoted convention (foreign units per USD) and its reciprocal (USD
    per foreign unit) appear as separate columns, so a long-only TSMOM
    can express momentum in either direction.

    Returned index is daily UTC timestamps. Missing dates within a
    country's history are forward-filled at most 5 business days (FX
    holidays vary by country); longer gaps are left NaN so the
    strategy's eligibility logic excludes them.
    """
    long = fx_long_panel(start=start)
    long = long[long["country"].isin(countries)]

    wide = long.pivot(index="date", columns="country", values="rate").sort_index()
    # Localize to UTC for engine compatibility.
    wide.index = pd.DatetimeIndex(wide.index, tz="UTC")
    # Light forward-fill for typical FX holidays.
    wide = wide.ffill(limit=5)

    panels: dict[str, pd.Series] = {}
    for c in countries:
        if c not in wide.columns:
            continue
        s = wide[c].dropna()
        # Reframe as USD price per foreign unit and (optionally) its reciprocal.
        # Direct: "<country>/USD" = local price in USD (=1/wide[c])
        # Reciprocal: "USD/<country>" = the raw rate from the dataset
        if c == "Euro":
            quote_direct = "EUR/USD"
            quote_recip = "USD/EUR"
        elif c == "United Kingdom":
            quote_direct = "GBP/USD"
            quote_recip = "USD/GBP"
        elif c == "Japan":
            # Convention: USD/JPY = JPY per USD = wide[c] directly.
            quote_direct = "JPY/USD"  # USD per JPY = 1/wide[c]
            quote_recip = "USD/JPY"
        elif c == "Switzerland":
            quote_direct = "CHF/USD"
            quote_recip = "USD/CHF"
        elif c == "Canada":
            quote_direct = "CAD/USD"
            quote_recip = "USD/CAD"
        elif c == "Australia":
            quote_direct = "AUD/USD"
            quote_recip = "USD/AUD"
        elif c == "New Zealand":
            quote_direct = "NZD/USD"
            quote_recip = "USD/NZD"
        elif c == "Sweden":
            quote_direct = "SEK/USD"
            quote_recip = "USD/SEK"
        elif c == "Norway":
            quote_direct = "NOK/USD"
            quote_recip = "USD/NOK"
        else:
            quote_direct = f"{c}/USD"
            quote_recip = f"USD/{c}"

        panels[quote_direct] = 1.0 / s  # USD per foreign unit
        if include_reciprocals:
            panels[quote_recip] = s

    return pd.DataFrame(panels).sort_index()


def vix_close(start: str = "2000-01-01") -> pd.Series:
    raw = _fetch(VIX_URL, "vix.csv")
    df = pd.read_csv(BytesIO(raw))
    df["DATE"] = pd.to_datetime(df["DATE"])
    df = df[df["DATE"] >= pd.Timestamp(start)].sort_values("DATE")
    s = df.set_index("DATE")["CLOSE"].astype(float)
    s.index = pd.DatetimeIndex(s.index, tz="UTC")
    s.name = "VIX"
    return s
