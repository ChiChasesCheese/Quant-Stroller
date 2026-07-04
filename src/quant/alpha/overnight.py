"""Overnight vs intraday return decomposition.

Economic thesis
---------------
Lou, Polk, Skouras (2019, "A Tug of War: Overnight versus Intraday Expected Returns")
decompose the total daily return of a US stock/ETF into two orthogonal legs:

    overnight_t = open_t / close_{t-1} - 1
    intraday_t  = close_t / open_t     - 1

Total close-to-close return = (1 + overnight) * (1 + intraday) - 1 ≈ overnight + intraday.

The two legs are *not* interchangeable — they capture different investor cohorts.
Overnight returns are dominated by institutional order flow that accumulates around
the auction (post-close news, retail after-hours buying → market-on-open imbalance);
intraday returns are dominated by HFT / noise-trader activity. Empirically, on many
US equity indices and sector ETFs, the overnight leg has carried essentially all the
long-run drift while the intraday leg has been near-zero or negative — a "tug of war"
where the overnight side wins the cumulative return contest.

This module exposes two building blocks that any cross-sectional overnight strategy
can rank on. They are strictly causal (rolling backward-looking window) and safe to
pass to any Factor / PortfolioStrategy that already accepts a wide (date x asset)
panel.

The two are complementary — not redundant — because cs_momentum already ranks on
raw close-to-close return: it mixes both legs and cannot express "prefer the ETFs
whose gains came at night, not intraday". The overnight-only score isolates that.

Contract
--------
Both helpers accept the two wide (date x asset) panels aligned on the same index
and columns. NaN handling: an asset with a NaN price on either leg for a given day
contributes NaN to that day's leg return; the rolling sum tolerates leading NaNs
via ``min_periods=lookback`` (so a just-listed asset only becomes eligible once it
has ``lookback`` full days).

Both functions are pure, side-effect free, and do NOT peek at the future.
"""

from __future__ import annotations

import pandas as pd


def overnight_returns(open_px: pd.DataFrame, close_px: pd.DataFrame) -> pd.DataFrame:
    """Per-day overnight return per asset: ``open_t / close_{t-1} - 1``.

    Strictly causal — uses only ``close`` from the previous bar and ``open`` from the
    current bar. Both are observable at the current bar's open, so a signal that
    references this value at time t and trades at t+1 is not look-ahead.
    """
    if not open_px.index.equals(close_px.index):
        raise ValueError("open and close panels must share the same index")
    if not open_px.columns.equals(close_px.columns):
        raise ValueError("open and close panels must share the same columns")
    return open_px / close_px.shift(1) - 1.0


def intraday_returns(open_px: pd.DataFrame, close_px: pd.DataFrame) -> pd.DataFrame:
    """Per-day intraday return per asset: ``close_t / open_t - 1``. Strictly causal."""
    if not open_px.index.equals(close_px.index):
        raise ValueError("open and close panels must share the same index")
    if not open_px.columns.equals(close_px.columns):
        raise ValueError("open and close panels must share the same columns")
    return close_px / open_px - 1.0


def overnight_score(
    open_px: pd.DataFrame,
    close_px: pd.DataFrame,
    *,
    lookback: int,
) -> pd.DataFrame:
    """Rolling ``lookback``-day cumulative overnight return per asset.

    High score = the asset has stacked a lot of overnight gain over the window,
    regardless of what its intraday leg did. This is the ranking signal for a
    cross-sectional overnight-momentum strategy.
    """
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    on = overnight_returns(open_px, close_px)
    return on.rolling(lookback, min_periods=lookback).sum()


def overnight_minus_intraday_score(
    open_px: pd.DataFrame,
    close_px: pd.DataFrame,
    *,
    lookback: int,
) -> pd.DataFrame:
    """Rolling ``lookback``-day (cumulative overnight - cumulative intraday) per asset.

    High score = "night-heavy" asset: the recent drift came at night, not intraday.
    This is the tug-of-war spread: it prefers assets where institutional overnight
    flow dominates over HFT/noise intraday flow.
    """
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    on = overnight_returns(open_px, close_px)
    day = intraday_returns(open_px, close_px)
    return (on - day).rolling(lookback, min_periods=lookback).sum()
