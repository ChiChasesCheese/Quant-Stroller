"""Benchmark-relative performance stats (alpha / beta / IR / market change).

freqtrade reports a single "Market change" line so you can tell whether a
backtest's profit actually beat passively holding the basket. These functions
go a step further than a raw difference: they regress the strategy's daily
returns on a benchmark return series to separate *beta* (the part you'd get for
free by levering the benchmark) from *alpha* (the genuinely added return), and
report an *information ratio* (active return per unit of tracking error).

All inputs are aligned daily return Series. Indices are inner-joined on common
dates and NaN rows dropped before any math, and a degenerate zero-variance
benchmark yields ``NaN`` rather than a div-by-zero crash — so a strategy that
beat +80% only because the market did +120% shows the negative alpha it earned.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _align(returns: pd.Series, benchmark: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Inner-join on common dates and drop NaN rows from either series."""
    joined = pd.concat({"r": returns, "b": benchmark}, axis=1, join="inner").dropna()
    return joined["r"], joined["b"]


def _is_constant(s: pd.Series) -> bool:
    """True when ``s`` has effectively zero dispersion.

    A genuinely constant series still has a tiny non-zero ``std`` from float
    round-off (e.g. ``Series(0.01).var()`` is ~3e-36, not 0), so we compare the
    dispersion to the series' own magnitude rather than testing ``== 0`` — that
    keeps the degenerate-benchmark guard from being defeated by round-off.
    """
    sd = float(s.std())
    if not np.isfinite(sd):
        return True
    scale = max(float(s.abs().mean()), 1.0)
    return sd <= 1e-12 * scale


def beta(returns: pd.Series, benchmark: pd.Series) -> float:
    """Market beta ``Cov(r, b) / Var(b)`` — the benchmark-leverage of returns.

    Returns ``NaN`` when the benchmark has zero variance (nothing to regress on).
    """
    r, b = _align(returns, benchmark)
    if len(b) < 2 or _is_constant(b):
        return float("nan")
    return float(r.cov(b) / b.var())


def alpha(returns: pd.Series, benchmark: pd.Series, *, periods_per_year: int = 252) -> float:
    """Annualized Jensen's alpha: ``(mean(r) - beta * mean(b)) * periods_per_year``.

    The per-period intercept of the return-on-benchmark regression, scaled to a
    yearly figure. ``NaN`` when beta is undefined (zero-variance benchmark).
    """
    r, b = _align(returns, benchmark)
    be = beta(r, b)
    if not np.isfinite(be):
        return float("nan")
    return float((r.mean() - be * b.mean()) * periods_per_year)


def information_ratio(
    returns: pd.Series, benchmark: pd.Series, *, periods_per_year: int = 252
) -> float:
    """Annualized active return per unit of tracking error.

    ``mean(active) / std(active) * sqrt(periods_per_year)`` with
    ``active = returns - benchmark``. ``NaN`` when active return has zero
    dispersion (a constant offset tracks the benchmark perfectly).
    """
    r, b = _align(returns, benchmark)
    active = r - b
    if len(active) < 2 or _is_constant(active):
        return float("nan")
    return float(active.mean() / active.std() * np.sqrt(periods_per_year))


def market_change(benchmark: pd.Series) -> float:
    """Total compounded return of the benchmark over the period (freqtrade's
    "Market change") — the passive buy-and-hold yardstick to beat."""
    b = benchmark.dropna()
    if b.empty:
        return float("nan")
    return float((1.0 + b).prod() - 1.0)


def relative_summary(returns: pd.Series, benchmark: pd.Series) -> dict[str, float]:
    """One-call benchmark comparison: beta, annualized alpha, information ratio,
    benchmark market change, and the strategy's own total compounded return."""
    r, b = _align(returns, benchmark)
    return {
        "beta": beta(r, b),
        "alpha": alpha(r, b),
        "information_ratio": information_ratio(r, b),
        "market_change": market_change(b),
        "total_return": float((1.0 + r).prod() - 1.0) if not r.empty else float("nan"),
    }
