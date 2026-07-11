"""Rebalance timing luck (Corey Hoffstein) — diagnostic + tranche construction.

A monthly signal rebalanced on a *different* intra-month day (1st vs 10th vs last
trading day) produces a materially different Sharpe path. That dispersion is **luck,
not alpha** — variance injected purely by an arbitrary calendar choice. Hoffstein's
fix: hold the average of ``K`` overlapping tranches, each rebalancing on an
evenly-staggered intra-month day; the timing variance of the averaged book falls like
``~1/sqrt(K)``.

Everything here is a **pure, strictly causal** transform of a daily target-weight panel
``(date x code)`` — "what the strategy would hold if it rebalanced today" — decoupled
from any specific signal, exactly like the rest of ``quant.portfolio``. Zero new data,
zero new alpha, does not consume an ``n_trials`` budget.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd


def _day_of_month_counter(idx: pd.DatetimeIndex) -> np.ndarray:
    """Trading days elapsed since the current month's first bar (0 on the first bar).

    Counts *forward from the front* of each month, so — unlike a "last day of month"
    rule — the offset of a past bar never shifts when future bars are truncated (the
    same causality trick as ``alpha.cross_section._month_start``)."""
    per = idx.to_period("M").to_numpy()
    out = np.zeros(len(idx), dtype=int)
    count = 0
    for i in range(len(idx)):
        if i > 0 and per[i] == per[i - 1]:
            count += 1
        else:
            count = 0
        out[i] = count
    return out


def rebalance_on_offset(daily_target: pd.DataFrame, offset: int) -> pd.DataFrame:
    """Sample the daily target-weight panel on the ``offset``-th trading day of each
    month (0 = first trading day) and hold (ffill) until the next rebalance.

    NaN target cells are treated as flat (0). A month with fewer than ``offset+1``
    trading days simply skips its rebalance and carries the prior book forward — still
    causal, never crashes. The warmup before the first rebalance holds that first
    rebalance's target (a bounded inception convention, stable under tail truncation)."""
    tgt = daily_target.fillna(0.0)
    dom = _day_of_month_counter(tgt.index)
    is_reb = pd.Series(dom == offset, index=tgt.index)  # per-row rebalance mask
    # keep target rows only on rebalance days (axis=0 aligns the mask on rows, not
    # columns); ffill the last rebalance forward, bfill the inception warmup from the
    # first rebalance (fillna guards the never-rebalanced pathological case -> flat).
    return tgt.where(is_reb, other=np.nan, axis=0).ffill().bfill().fillna(0.0)


def book_returns(weights: pd.DataFrame, returns: pd.DataFrame) -> pd.Series:
    """Per-bar book return = yesterday's weights earn today's return
    (``weights.shift(1) * returns`` summed across names). The first bar earns nothing."""
    w, r = weights.align(returns, join="inner")
    return (w.shift(1) * r).sum(axis=1, min_count=1)


def book_sharpe(
    weights: pd.DataFrame, returns: pd.DataFrame, *, periods_per_year: int = 252
) -> float:
    """Annualized Sharpe of the book's per-bar returns (0.0 when there is no variance)."""
    r = book_returns(weights, returns).dropna()
    sd = float(r.std())
    if not r.size or sd == 0.0 or np.isnan(sd):
        return 0.0
    return float(r.mean() / sd * np.sqrt(periods_per_year))


@dataclass(frozen=True)
class TimingLuckResult:
    """Timing-luck diagnostic for one monthly signal.

    ``sharpe_by_offset`` is the annualized Sharpe of the held book for each intra-month
    rebalance offset; ``bandwidth = max - min`` is the raw timing-luck span and ``std``
    its dispersion across offsets. A wide bandwidth means the calendar day you happen to
    rebalance on materially decides the result — a candidate for tranche-ing."""

    sharpe_by_offset: pd.Series
    bandwidth: float
    std: float


def timing_luck_bandwidth(
    daily_target: pd.DataFrame,
    returns: pd.DataFrame,
    *,
    offsets: Iterable[int],
    periods_per_year: int = 252,
) -> TimingLuckResult:
    """For each intra-month rebalance ``offset``, rebuild the held book and score its
    annualized Sharpe; report the per-offset series plus bandwidth and std.

    A constant target (same book regardless of rebalance day) yields ``bandwidth == 0``
    exactly — there is no timing luck to reduce."""
    offs = list(offsets)
    sharpes = {
        o: book_sharpe(
            rebalance_on_offset(daily_target, o), returns, periods_per_year=periods_per_year
        )
        for o in offs
    }
    series = pd.Series(sharpes, dtype=float)
    bandwidth = float(series.max() - series.min())
    std = float(series.std(ddof=1)) if series.size > 1 else 0.0
    return TimingLuckResult(sharpe_by_offset=series, bandwidth=bandwidth, std=std)


def tranche_weights(daily_target: pd.DataFrame, *, offsets: Iterable[int]) -> pd.DataFrame:
    """Average the per-offset held-weight panels into one timing-luck-reduced book.

    ``offsets=[o]`` (K=1) degrades exactly to the single-point book on offset ``o``
    (backward compatible); K>1 averages evenly-staggered tranches so the timing variance
    of the combined book shrinks."""
    offs = list(offsets)
    if not offs:
        raise ValueError("tranche_weights needs at least one offset")
    books = [rebalance_on_offset(daily_target, o) for o in offs]
    return sum(books[1:], start=books[0]) / len(books)
