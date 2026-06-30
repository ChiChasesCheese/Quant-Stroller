"""Liquidity filter — restrict a cross-sectional universe to tradeable names.

A common backtest trap: a cross-sectional 'alpha' that is really concentrated in illiquid
micro-caps you could never trade at scale. This builds a causal tradeable mask from rolling
average dollar volume (ADV = close x volume), so a strategy holds only names that were liquid
enough on the prior bar. The freqtrade VolumePairList analog for research panels."""

from __future__ import annotations

import pandas as pd


def dollar_volume(close: pd.DataFrame, volume: pd.DataFrame) -> pd.DataFrame:
    """Per-name dollar volume (price x shares), aligned on close's index/columns."""
    return close * volume.reindex(index=close.index, columns=close.columns)


def amihud_illiquidity(
    close: pd.DataFrame, volume: pd.DataFrame, *, scale: float = 1e6
) -> pd.Series:
    """Amihud (2002) illiquidity: average absolute return per dollar traded, per name.

    ``ILLIQ_i = mean_t( |return_{i,t}| / (close x volume)_{i,t} )`` — high when a name's price
    moves a lot on little volume (illiquid, expensive to trade at size), low for a deep name. The
    canonical price-impact-per-dollar measure, the capacity/impact companion to the
    Corwin-Schultz + sqrt-impact cost model (:mod:`quant.backtest.costs`) and the
    turnover/cost-drag tools. Scaled by ``scale`` (Amihud's ``1e6`` convention -> impact per $1M).
    Bars with zero/NaN dollar volume are skipped (no divide-by-zero); returns one value per name."""
    rets = close.pct_change(fill_method=None).abs()
    dvol = dollar_volume(close, volume)
    daily = rets / dvol.where(dvol > 0.0)
    return daily.mean(axis=0, skipna=True) * scale


def liquidity_mask(
    close: pd.DataFrame, volume: pd.DataFrame, *, min_dollar_volume: float, window: int = 21
) -> pd.DataFrame:
    """Boolean tradeable mask: True where a name's trailing `window`-bar average dollar volume
    (known as of the prior bar) is at least `min_dollar_volume`. Causal — today's volume cannot
    make a name tradeable today."""
    adv = dollar_volume(close, volume).rolling(window).mean()
    return (adv.shift(1) >= min_dollar_volume).fillna(False)


def apply_liquidity_filter(panel: pd.DataFrame, mask: pd.DataFrame) -> pd.DataFrame:
    """NaN out cells the mask marks untradeable (so downstream ranking/weighting skips them)."""
    aligned = mask.reindex(index=panel.index, columns=panel.columns).fillna(False)
    return panel.where(aligned)
