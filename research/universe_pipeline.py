"""Composable point-in-time universe selection — a cross-sectional analog of
freqtrade's pairlist pipeline.

Research-zone module (qs-6yyk.1): moved here from ``quant.data.universe_pipeline`` because
``research/universe_pipeline_demo.py`` was its only consumer. Import as a sibling
(``from universe_pipeline import ...``) when running ``python research/<script>.py``.

freqtrade chains pairlist *handlers* (a VolumePairList generator + AgeFilter /
PriceFilter / SpreadFilter / VolatilityFilter ...) so "which pairs may I trade
today" is a declarative, reorderable pipeline.  We do the same, but panel-native
and point-in-time: every filter takes a boolean eligibility **mask** (dates x
tickers) plus the data bundle and returns a *tighter* mask.  Filters only ever
turn cells ``True -> False`` (monotone tightening); they never resurrect a cell.

The headline difference from freqtrade: our first handler is usually
``MembershipFilter`` carrying a point-in-time index-membership matrix (e.g. the
survivorship-free S&P 500), which freqtrade has no concept of.  Multiply the
resulting mask into a weight panel and a strategy automatically holds only names
that were tradable *as of each date*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np
import pandas as pd


@runtime_checkable
class UniverseFilter(Protocol):
    """A handler in the universe pipeline.

    ``apply`` receives the running eligibility mask and the data bundle and must
    return a mask that is a subset of the input (monotone tightening)."""

    name: str

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame: ...


def _as_bool(frame: pd.DataFrame) -> pd.DataFrame:
    """Coerce a (possibly NaN-bearing) comparison result to a clean bool frame."""
    return frame.fillna(False).astype(bool)


def eligible_mask(bundle: dict[str, pd.DataFrame], *, key: str = "close") -> pd.DataFrame:
    """Base mask: a cell is eligible where we actually have a price for it."""
    return bundle[key].notna()


def _dollar_volume(
    bundle: dict[str, pd.DataFrame], close_key: str, volume_key: str
) -> pd.DataFrame:
    return bundle[close_key] * bundle[volume_key]


@dataclass
class MembershipFilter:
    """AND the mask with a point-in-time membership matrix (dates x tickers).

    This is our differentiator over freqtrade: it encodes *who was in the index
    on date X*, including names later dropped or bankrupt, so the universe is
    survivorship-free."""

    membership: pd.DataFrame
    name: str = "membership"

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        member = self.membership.reindex(index=mask.index, columns=mask.columns, fill_value=False)
        return mask & _as_bool(member)


@dataclass
class PriceFilter:
    """Drop names trading below ``min_price`` (penny-stock / bad-tick guard)."""

    min_price: float
    key: str = "close"
    name: str = "price"

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return mask & _as_bool(bundle[self.key] >= self.min_price)


@dataclass
class AgeFilter:
    """Require at least ``min_bars`` of available history before a name is tradable.

    Age is counted from a ticker's first non-NaN bar, so names that list mid-panel
    are correctly held out for their first ``min_bars`` sessions (IPO-noise guard)."""

    min_bars: int
    key: str = "close"
    name: str = "age"

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        available = bundle[self.key].notna()
        age = available.cumsum()
        return mask & _as_bool(age >= self.min_bars)


@dataclass
class LiquidityFilter:
    """Keep names whose rolling average dollar volume clears a floor.

    The cross-sectional analog of freqtrade's VolumePairList: don't let the
    strategy hold what it cannot realistically trade."""

    min_dollar_volume: float
    window: int = 21
    close_key: str = "close"
    volume_key: str = "volume"
    name: str = "liquidity"

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        dv = _dollar_volume(bundle, self.close_key, self.volume_key)
        adv = dv.rolling(self.window, min_periods=1).mean()
        return mask & _as_bool(adv >= self.min_dollar_volume)


@dataclass
class TopNLiquidity:
    """Keep only the ``n`` most liquid names *per day* (among still-eligible cells).

    Mirrors freqtrade's VolumePairList top-N generator, but applied point-in-time
    so the tradable breadth is bounded each session."""

    n: int
    window: int = 21
    close_key: str = "close"
    volume_key: str = "volume"
    name: str = "topn_liquidity"

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        dv = _dollar_volume(bundle, self.close_key, self.volume_key)
        adv = dv.rolling(self.window, min_periods=1).mean()
        ranked = adv.where(mask).rank(axis=1, ascending=False, method="first")
        return mask & _as_bool(ranked <= self.n)


@dataclass
class VolatilityFilter:
    """Keep names whose rolling annualized realized vol sits within a band.

    ``min_ann_vol`` screens out dead/illiquid names; ``max_ann_vol`` screens out
    blow-up risk — freqtrade's VolatilityFilter, panel-native."""

    min_ann_vol: float | None = None
    max_ann_vol: float | None = None
    window: int = 21
    key: str = "close"
    periods_per_year: int = 252
    name: str = "volatility"

    def apply(self, mask: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        rets = bundle[self.key].pct_change()
        ann_vol = rets.rolling(self.window).std() * np.sqrt(self.periods_per_year)
        out = mask.copy()
        if self.min_ann_vol is not None:
            out &= _as_bool(ann_vol >= self.min_ann_vol)
        if self.max_ann_vol is not None:
            out &= _as_bool(ann_vol <= self.max_ann_vol)
        return out


def build_universe(
    filters: list[UniverseFilter],
    bundle: dict[str, pd.DataFrame],
    *,
    base: pd.DataFrame | None = None,
    key: str = "close",
) -> pd.DataFrame:
    """Run the pipeline: start from a base eligibility mask and apply each filter
    in order.  The result is a boolean (dates x tickers) mask you can multiply
    into a weight panel."""
    mask = base if base is not None else eligible_mask(bundle, key=key)
    mask = _as_bool(mask)
    for f in filters:
        mask = _as_bool(f.apply(mask, bundle))
    return mask


def summarize_universe(mask: pd.DataFrame) -> dict[str, float]:
    """Diagnostics for a universe mask: breadth and day-to-day churn."""
    if mask.empty:
        return {
            "n_tickers": 0.0,
            "avg_names_per_day": 0.0,
            "max_names_per_day": 0.0,
            "min_names_per_day": 0.0,
            "avg_daily_churn": 0.0,
        }
    m = mask.astype(bool)
    per_day = m.sum(axis=1)
    churn = (m != m.shift()).iloc[1:].sum(axis=1)
    return {
        "n_tickers": float(int(m.any(axis=0).sum())),
        "avg_names_per_day": float(per_day.mean()),
        "max_names_per_day": float(per_day.max()),
        "min_names_per_day": float(per_day.min()),
        "avg_daily_churn": float(churn.mean()) if len(churn) else 0.0,
    }
