"""Linear-regression slope (LRS) — rolling OLS of price on the bar index.

The retail-famous form is TA-Lib's ``LINEARREG_SLOPE(close, N)``: fit ``y = a + b·x``
by least squares over the last ``N`` bars with ``x = 0..N-1``, and trade the sign of
``b``. It is a *smoothed* trend estimate — unlike an MA crossover, which reads the gap
between two averages, the slope reads the drift of the fitted line directly, so it turns
one bar earlier on a clean trend and (this is the part the sales pitch omits) chops
harder in a range, because a flat window with noise still has a definite sign.

Three quantities come out of the same fit and this module exposes all three, because the
interesting research question is whether the fit-quality filter is what saves the rule:

* ``linreg_slope``   — ``b``, optionally normalized by the window's mean price so it reads
  as "fraction per bar" and is comparable across assets and across frequencies;
* ``linreg_r2``      — how much of the window's price variance the straight line explains.
  The classic discretionary filter is "only trade when R² is high", i.e. only when the
  window actually looks like a line rather than a cloud;
* ``LinregSlope`` / ``LinregR2`` — the same two behind the :class:`~quant.alpha.base.Factor`
  seam.

**Causality.** Every window ends at bar ``t`` and uses only bars ``t-N+1..t``; nothing here
reads forward. ``run_experiment``'s truncation gate is what actually proves that, and the
research battery in ``research/linreg_slope_e2e.py`` runs it.

**Numerics.** The slope is an FIR filter with fixed centered weights
(``x - mean(x)``) — computed as a convolution rather than as
``Σxy - n·x̄·ȳ`` over absolute bar indices, which subtracts two ~1e8 quantities to
recover a ~1e5 one. R² is then ``b²·Sxx/Syy``, with ``Syy`` from pandas' stabilized rolling
variance, so no expression here relies on catastrophic cancellation.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

from quant.alpha.base import Factor

#: ``"none"`` keeps the raw price-units-per-bar slope (TA-Lib's ``LINEARREG_SLOPE``);
#: ``"price"`` divides by the window's mean price → fraction per bar, which is what makes
#: a $400 index and a $40k coin comparable in one cross-section.
Normalize = Literal["none", "price"]


def _check_window(window: int) -> int:
    if window < 2:
        raise ValueError(f"window must be >= 2 (a line needs two points), got {window}")
    return int(window)


def _slope_1d(y: np.ndarray, window: int) -> np.ndarray:
    """Rolling OLS slope of ``y`` on ``0..window-1``, NaN until the window is full.

    ``np.convolve(y, w[::-1], "valid")[i] == Σ_m y[i+m]·w[m]`` — the window that *starts*
    at ``i``, i.e. the one ending at ``i+window-1``, which is why the result is written
    from ``window-1`` onward. A NaN anywhere in a window poisons exactly that window
    (same semantics as ``rolling(window, min_periods=window)``), which is what a
    not-yet-listed asset should do.
    """
    x = np.arange(window, dtype=float)
    xc = x - x.mean()
    sxx = float((xc**2).sum())
    out = np.full(y.shape, np.nan, dtype=float)
    if y.size >= window:
        out[window - 1 :] = np.convolve(y, xc[::-1], mode="valid") / sxx
    return out


def _as_frame(prices: pd.Series | pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    if isinstance(prices, pd.Series):
        return prices.to_frame("_"), True
    return prices, False


def _restore(
    out: pd.DataFrame, *, was_series: bool, like: pd.Series | pd.DataFrame
) -> pd.Series | pd.DataFrame:
    if was_series:
        assert isinstance(like, pd.Series)
        return out["_"].rename(like.name)
    return out


def linreg_slope(
    prices: pd.Series | pd.DataFrame,
    window: int = 20,
    *,
    normalize: Normalize = "none",
) -> pd.Series | pd.DataFrame:
    """Rolling least-squares slope of ``prices`` against the bar index.

    Accepts a single series or a wide panel (one column per asset) and returns the same
    shape. ``normalize="price"`` divides by the window's mean price, turning price units
    per bar into *fraction* per bar — the form to use when several assets share one
    cross-section, or when the same rule is compared across bar frequencies.
    """
    n = _check_window(window)
    frame, was_series = _as_frame(prices)
    y = frame.astype(float)
    slope = pd.DataFrame(
        {c: _slope_1d(y[c].to_numpy(dtype=float), n) for c in y.columns},
        index=y.index,
    )
    if normalize == "price":
        mean_px = y.rolling(n, min_periods=n).mean().abs().replace(0.0, np.nan)
        slope = slope / mean_px
    elif normalize != "none":
        raise ValueError(f"unknown normalize={normalize!r} (expected 'none' or 'price')")
    return _restore(slope, was_series=was_series, like=prices)


def linreg_r2(prices: pd.Series | pd.DataFrame, window: int = 20) -> pd.Series | pd.DataFrame:
    """R² of the same rolling fit — how line-like the window is, in ``[0, 1]``.

    ``r² = Sxy²/(Sxx·Syy) = b²·Sxx/Syy``. A window with zero price variance (``Syy == 0``)
    has no variance to explain and returns NaN rather than an ``inf`` or a fabricated 1.0:
    downstream filters treat NaN as "do not trade", which is the honest reading of a
    perfectly flat window.
    """
    n = _check_window(window)
    frame, was_series = _as_frame(prices)
    y = frame.astype(float)
    x = np.arange(n, dtype=float)
    sxx = float(((x - x.mean()) ** 2).sum())
    slope = linreg_slope(y, n)
    assert isinstance(slope, pd.DataFrame)
    syy = (y.rolling(n, min_periods=n).var(ddof=0) * n).replace(0.0, np.nan)
    r2 = (slope**2) * sxx / syy
    return _restore(r2.clip(upper=1.0), was_series=was_series, like=prices)


class LinregSlope(Factor):
    """The rolling OLS slope as a :class:`~quant.alpha.base.Factor` column."""

    def __init__(self, window: int = 20, normalize: Normalize = "price") -> None:
        self.window = _check_window(window)
        self.normalize: Normalize = normalize
        self.name = f"linreg_slope_{self.window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        out = linreg_slope(bars["close"], self.window, normalize=self.normalize)
        assert isinstance(out, pd.Series)
        return out


class LinregR2(Factor):
    """Fit quality of the same window — the "is this actually a line?" filter."""

    def __init__(self, window: int = 20) -> None:
        self.window = _check_window(window)
        self.name = f"linreg_r2_{self.window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        out = linreg_r2(bars["close"], self.window)
        assert isinstance(out, pd.Series)
        return out
