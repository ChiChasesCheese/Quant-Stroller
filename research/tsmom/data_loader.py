"""Fetch FX (Fed H.10 daily) + WTI oil panels from public mirrors and cache.

Why we don't go through `quant.data.sources` here
-------------------------------------------------
The yfinance / ccxt sources require outbound network to Yahoo and crypto
exchange APIs respectively, both of which the sandbox running this agent
blocks. The Fed H.10 dataset is mirrored on raw.githubusercontent.com,
which is allow-listed. This loader is a one-off bridge so the strategy
can be backtested in this environment; production usage would route
through a dedicated FX adapter.

Output panels
-------------
Each loader returns a wide DataFrame indexed by UTC date, with one column
per asset, holding *USD-denominated prices* so that ``pct_change`` of a
column equals the return of holding that asset funded in USD:

  - FX columns (``EUR``, ``JPY``, ``GBP``, ...): the *USD value of one
    unit of foreign currency*. The Fed H.10 raw file quotes "foreign
    per USD" (e.g., 156.44 JPY per 1 USD), so we invert to get
    "USD per 1 foreign". After inversion, going long a column = buying
    that foreign currency vs USD — and `pct_change` gives the spot
    PnL of that long position.
  - Commodity column (``WTI``): WTI crude oil USD spot price (already
    USD-denominated, no inversion needed).
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import requests

CACHE_DIR = Path(__file__).resolve().parent / "_cache"
CACHE_DIR.mkdir(exist_ok=True)

FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"
WTI_URL = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv"

# Fed H.10 country names → ISO codes for column naming.  Restrict to the G10
# basket plus a few additional liquid pairs (SEK / NOK), which is the
# standard FX TSMOM universe in the literature.  We exclude pegged or
# managed currencies (HKD, CNY, SGD, DKK has DKK-EUR peg) where TSMOM
# fundamentally cannot work — the rate is policy-bound, not trend-bound.
G10_FX_MAP = {
    "Euro": "EUR",
    "Japan": "JPY",
    "United Kingdom": "GBP",
    "Switzerland": "CHF",
    "Canada": "CAD",
    "Australia": "AUD",
    "New Zealand": "NZD",
    "Sweden": "SEK",
    "Norway": "NOK",
}


def _fetch_csv(url: str, cache_name: str) -> pd.DataFrame:
    cache_path = CACHE_DIR / cache_name
    if cache_path.exists():
        return pd.read_csv(cache_path)
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    cache_path.write_bytes(resp.content)
    return pd.read_csv(io.BytesIO(resp.content))


def load_fx_panel(start: str = "2018-01-01", end: str | None = None) -> pd.DataFrame:
    """Wide ts-by-currency panel of USD-per-foreign daily spot rates.

    Args:
        start: ISO date string, inclusive.
        end: ISO date string, exclusive. None = no upper bound.

    Returns:
        DataFrame with a UTC DatetimeIndex named ``ts`` and one column per
        currency (e.g. EUR, JPY, GBP). Values are USD per 1 unit of foreign
        currency (so going long a column = long that currency vs USD).
    """
    raw = _fetch_csv(FX_URL, "fed_h10_daily.csv")
    raw["Date"] = pd.to_datetime(raw["Date"], utc=True)
    raw = raw[raw["Country"].isin(G10_FX_MAP)]
    wide = raw.pivot(index="Date", columns="Country", values="Exchange rate")
    wide = wide.rename(columns=G10_FX_MAP)
    # Fed H.10 quotes foreign-per-USD for all of these → invert.
    wide = 1.0 / wide.astype(float)
    wide.index.name = "ts"
    wide = wide.sort_index()
    wide = wide.loc[start:end] if end else wide.loc[start:]
    # Drop full-NaN columns (any currency missing for the whole window)
    wide = wide.dropna(axis=1, how="all")
    # Forward-fill weekend / holiday gaps for any currency that has a
    # missing print but the others don't (FX bank holidays differ).
    wide = wide.ffill()
    return wide


def load_wti_panel(start: str = "2018-01-01", end: str | None = None) -> pd.DataFrame:
    """WTI crude oil USD spot price as a 1-column wide panel.

    Note on 2020-04-20 anomaly: the dataset records WTI at -$36.98 on that
    date — this is the front-month CME futures settlement, not the cash
    spot, which never actually transacted negative. Backtesting engines
    (vectorbt) refuse non-positive prices, and a single one-day anomaly
    in a 7-year backtest doesn't deserve special-case modeling. We
    floor the series at the prior day's close where it would otherwise
    be ≤ 0; this preserves the subsequent rebound's path while keeping
    PortfolioEngine well-defined.
    """
    raw = _fetch_csv(WTI_URL, "wti_daily.csv")
    raw["Date"] = pd.to_datetime(raw["Date"], utc=True)
    raw = raw.sort_values("Date").set_index("Date")
    raw.index.name = "ts"
    s = raw["Price"].astype(float).rename("WTI")
    s = s.where(s > 0).ffill()  # forward-fill across non-positive prints
    s = s.loc[start:end] if end else s.loc[start:]
    return s.to_frame()


def load_combined_panel(start: str = "2018-01-01", end: str | None = None) -> pd.DataFrame:
    """FX + WTI joined on common business days (inner join on FX index).

    Returns a panel ready to be fed into a long-only PortfolioStrategy.
    """
    fx = load_fx_panel(start=start, end=end)
    wti = load_wti_panel(start=start, end=end)
    panel = fx.join(wti, how="left")
    panel = panel.ffill().dropna(how="any")
    return panel


if __name__ == "__main__":
    panel = load_combined_panel(start="2019-01-01")
    print(f"Panel shape: {panel.shape}")
    print(f"Date range:  {panel.index.min()} → {panel.index.max()}")
    print(f"Columns:     {list(panel.columns)}")
    print(panel.head())
    print(panel.tail())
