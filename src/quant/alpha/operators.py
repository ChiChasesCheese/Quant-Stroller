"""Formulaic-alpha operator vocabulary (WorldQuant Alpha101 / GTJA Alpha191 primitives).

Every operator maps a ``(dates x tickers)`` panel to a same-shaped panel and is strictly
**causal**: cross-sectional ops (``rank``) use only the current row; time-series ops
(``ts_*``, ``delta``, ``correlation``, ``decay_linear``) roll over the *past* window only, so a
truncation-invariance check holds for any alpha built from them. This is the shared substrate
under both public factor zoos — Alpha101 (Kakushadze 2016, arXiv:1601.00991) and GTJA Alpha191
(Guotai Junan 2017) are just formulas over these.
"""

from __future__ import annotations

from typing import TypeAlias

import numpy as np
import pandas as pd

Panel: TypeAlias = pd.DataFrame


# --------------------------------------------------------------- cross-sectional
def rank(x: Panel) -> Panel:
    """Cross-sectional percentile rank within each date (0..1)."""
    return x.rank(axis=1, pct=True)


def scale(x: Panel, a: float = 1.0) -> Panel:
    """Rescale each row so the sum of absolute values is ``a`` (L1-normalized book)."""
    denom = x.abs().sum(axis=1).replace(0.0, np.nan)
    return x.div(denom, axis=0) * a


def signedpower(x: Panel, a: float) -> Panel:
    return np.sign(x) * x.abs().pow(a)


def log(x: Panel) -> Panel:
    return np.log(x.where(x > 0))


# ------------------------------------------------------------------- time-series
def delay(x: Panel, d: int) -> Panel:
    """Value ``d`` periods ago."""
    return x.shift(d)


def delta(x: Panel, d: int) -> Panel:
    """Change over ``d`` periods: x_t - x_{t-d}."""
    return x - x.shift(d)


def ts_sum(x: Panel, d: int) -> Panel:
    return x.rolling(d).sum()


def ts_mean(x: Panel, d: int) -> Panel:
    return x.rolling(d).mean()


def stddev(x: Panel, d: int) -> Panel:
    return x.rolling(d).std()


def ts_min(x: Panel, d: int) -> Panel:
    return x.rolling(d).min()


def ts_max(x: Panel, d: int) -> Panel:
    return x.rolling(d).max()


def product(x: Panel, d: int) -> Panel:
    return x.rolling(d).apply(np.prod, raw=True)


def ts_rank(x: Panel, d: int) -> Panel:
    """Rolling time-series rank of the current value within the trailing window (0..1)."""
    return x.rolling(d).apply(lambda w: float((w <= w[-1]).mean()), raw=True)


def ts_argmax(x: Panel, d: int) -> Panel:
    """Position (0 = oldest) of the max within the trailing d-window."""
    return x.rolling(d).apply(lambda w: float(np.argmax(w)), raw=True)


def ts_argmin(x: Panel, d: int) -> Panel:
    return x.rolling(d).apply(lambda w: float(np.argmin(w)), raw=True)


def correlation(x: Panel, y: Panel, d: int) -> Panel:
    """Rolling Pearson correlation of matching columns over the trailing d-window."""
    return x.rolling(d).corr(y)


def covariance(x: Panel, y: Panel, d: int) -> Panel:
    return x.rolling(d).cov(y)


def decay_linear(x: Panel, d: int) -> Panel:
    """Linearly-weighted moving average; the most recent day gets the heaviest weight d.

    pandas passes the rolling window oldest->newest, so weights ``[1, 2, ..., d]`` put weight d
    on the current bar (the Alpha101 convention), rescaled to sum 1."""
    w = np.arange(1, d + 1, dtype=float)
    w /= w.sum()
    return x.rolling(d).apply(lambda a: float(np.dot(a, w)), raw=True)


def pct(x: Panel, d: int) -> Panel:
    """Percent change over ``d`` periods: x_t / x_{t-d} - 1 — the multiplicative twin of
    :func:`delta`. Promoted from the jungle DSL (2026-07-15): a panel primitive with nothing
    miner-specific about it belongs in the shared substrate."""
    return x.pct_change(d, fill_method=None)


def skew(x: Panel, d: int) -> Panel:
    """Rolling sample skewness over the trailing ``d`` window (past-only, like all ts ops)."""
    return x.rolling(d).skew()


def kurt(x: Panel, d: int) -> Panel:
    """Rolling excess kurtosis over the trailing ``d`` window."""
    return x.rolling(d).kurt()


def ts_zscore(x: Panel, d: int) -> Panel:
    """Rolling TIME-SERIES z-score: (x - Ma(x,d)) / Std(x,d), trailing window only.

    Named ``ts_`` deliberately: ``quant.alpha.features.cs_zscore`` is the cross-sectional
    (within-date) standardization — a different animal that shares nothing but the word."""
    mean = x.rolling(d).mean()
    std = x.rolling(d).std().replace(0.0, np.nan)
    return (x - mean) / std


# ----------------------------------------------------- stair-step (slow panel) guards
# Fundamentals update quarterly and forward-fill to a daily grid, so a naive time-series op
# over a short window sees a constant (zero variance -> noise). These two atoms make a formula
# staleness-aware: measure how old a value is, or isolate the bars where it actually changed.
def days_since_change(x: Panel) -> Panel:
    """Bars since each cell's value last changed (``0`` on the bar it changes).

    On a stair-step panel (a quarterly fundamental ffilled to a daily grid) this is
    *staleness* — how many bars old the current number is, a natural down-weight for a stale
    filing. Strictly causal: row ``t`` looks back over rows ``<= t`` only, so truncating future
    rows never changes an earlier value. Cells with no value yet (leading NaN) stay NaN."""
    arr = x.to_numpy()
    n = len(x)
    changed = np.ones(arr.shape, dtype=bool)
    changed[1:] = arr[1:] != arr[:-1]  # NaN != NaN is True in numpy; masked back to NaN below
    row = np.arange(n)[:, None].astype(float)
    last = np.where(changed, row, np.nan)
    last = pd.DataFrame(last, index=x.index, columns=x.columns).ffill().to_numpy()
    out = row - last
    out[np.isnan(arr)] = np.nan
    return pd.DataFrame(out, index=x.index, columns=x.columns)


def on_update(x: Panel) -> Panel:
    """``x`` on the bar its value changes, ``NaN`` otherwise.

    Turns a forward-filled stair panel back into its sparse update *events*, so ``delta`` /
    ``delay`` / ``correlation`` act on real filings instead of repeated carry-forwards. The
    first observation counts as an update. Strictly causal (compares against the prior row)."""
    changed = x.ne(x.shift(1))
    return x.where(changed)
