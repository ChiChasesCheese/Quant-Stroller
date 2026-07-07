"""Conditional bond-duration signal: yield-curve slope z-score with a level floor.

Mechanism
---------
Fama-Bliss / Cochrane-Piazzesi established that a steep yield-curve slope forecasts
positive excess returns on long-duration Treasuries: when short rates are far below
long rates, holders of duration are being paid a term premium, and the future carry
plus roll-down is favorable. Concretely, the ``10y - 3m`` term spread is the cleanest
free signal for that premium (higher = more premium on offer, negative = curve inverted
and duration exposure is expected to *lose*).

We use a rolling z-score of the spread — normalizing to its own recent distribution
so the signal reads "unusually steep given the last five years", not "steep in
absolute levels" (the latter is regime-drifting). The z is clipped to [-1, +1] so a
single tail move can't lever the book past unit exposure. The signal is causal at
this layer (value at ``t`` uses only data up to ``t``); ``run_experiment``'s
``VectorEngine`` applies the one-bar execution shift on the way to the fill.

The second, orthogonal ingredient is a **level floor**: even if the slope says
"go long duration", we suppress positive weights when the long yield itself sits below
its trailing percentile. This is the specific 2020-2021 lesson: in the all-time-low
yield regime, expected forward returns for duration were *structurally* poor no matter
how positively-sloped the curve looked, and any naive slope trade took the full brunt
of the 2022 rate-shock. The floor gates entries, not exits — a signal that is already
short is left alone.

The exposed API is deliberately two pure functions on aligned pandas Series /
DataFrames, no I/O, no engine coupling, suitable for reuse as a model feature or
as the signal_fn of :func:`quant.experiment.harness.run_experiment`.
"""

from __future__ import annotations

import pandas as pd


def slope_zscore(
    long_yield: pd.Series,
    short_yield: pd.Series,
    *,
    lookback_days: int = 1260,
    min_periods: int | None = None,
) -> pd.Series:
    """Rolling z-score of the term spread ``long_yield - short_yield``, clipped to [-1, +1].

    ``lookback_days`` is the trailing window used for both the mean and the standard
    deviation. ``min_periods`` defaults to ``lookback_days // 2`` — enough data that
    the z-score is stable, but not so much that the early years of the sample are
    entirely lost. The returned series is **causal**: the value at time ``t`` uses
    only data up to and including ``t``. The one-bar execution shift lives in
    ``run_experiment``'s engine, not in this function — putting it here would
    double-lag decisions when the harness runs.
    """
    if min_periods is None:
        min_periods = lookback_days // 2
    long_a, short_a = long_yield.align(short_yield, join="inner")
    spread = long_a - short_a
    mean = spread.rolling(lookback_days, min_periods=min_periods).mean()
    std = spread.rolling(lookback_days, min_periods=min_periods).std(ddof=0)
    z = (spread - mean) / std.replace(0.0, float("nan"))
    return z.clip(lower=-1.0, upper=1.0)


def duration_signal(
    close: pd.DataFrame,
    *,
    long_yield: pd.Series,
    short_yield: pd.Series,
    lookback_days: int = 1260,
    yield_level_lookback_days: int | None = None,
    yield_level_percentile: float | None = None,
) -> pd.DataFrame:
    """One weight per (date, tradeable name), broadcast from the macro slope z-score.

    ``close`` is the tradeable-ETF price panel (e.g. TLT + IEF); its **columns** define
    the basket and its **index** the date range on which the signal is emitted. The
    macro yield series are reindexed to the close's index (forward-filled through
    weekends/holidays) so a real-time run always has *some* signal — the harness's
    engine adds the one-bar execution shift on top of an already-causal panel.

    When ``yield_level_percentile`` is set (with an accompanying
    ``yield_level_lookback_days`` window), positive weights are zeroed on dates where
    the long yield sits below that trailing percentile — the "don't buy duration when
    yields are historically cheap" guardrail against the 2020-2021 setup. Negative
    weights are left alone: a signal that is already short is not affected.

    Returns a ``(date x asset)`` DataFrame of weights in [-1, +1], one value per row
    broadcast across all names — the basket is signal-uniform, so no single ETF can
    carry a cherry-picked headline number.
    """
    if close.shape[1] == 0:
        return pd.DataFrame(index=close.index, columns=close.columns, dtype=float)
    z = slope_zscore(long_yield, short_yield, lookback_days=lookback_days)
    # align yields (which land on business-day midnight) to the close-panel dates
    z = z.reindex(close.index).ffill()

    if yield_level_percentile is not None:
        floor_lookback = yield_level_lookback_days or lookback_days
        long_reidx = long_yield.reindex(close.index).ffill()
        # trailing quantile: the causal analogue of "yield is currently below its
        # historic 30th percentile". min_periods matches the z-score's tolerance.
        floor = long_reidx.rolling(floor_lookback, min_periods=floor_lookback // 2).quantile(
            yield_level_percentile
        )
        below_floor = long_reidx < floor
        # zero out positive weights where the long yield is below the floor
        z = z.where(~below_floor | (z <= 0.0), 0.0)

    # Broadcast to all names. Do NOT shift here: ``run_experiment``'s VectorEngine
    # applies ``.shift(1)`` on the signal panel it receives, so a lag inside this
    # function would double-shift and force decisions to use two-day-stale info.
    # The truncation-invariance test at module scope pins the causality contract:
    # a value at ``t`` uses only data up to ``t``, and the engine turns that into a
    # position for ``t+1``.
    w = pd.DataFrame({c: z for c in close.columns}, index=close.index)
    return w[list(close.columns)].fillna(0.0)
