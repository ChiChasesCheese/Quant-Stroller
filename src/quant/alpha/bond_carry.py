"""Term-slope carry — a bond-timing signal from the yield curve.

Economic thesis
---------------
The slope of the risk-free yield curve predicts *bond* excess returns: a steep
curve implies a positive term premium on offer (long-duration bonds earn a
higher expected return than the short rate) plus a roll-down gain (as a 10y
bond ages into a 9y bond, its yield falls along the curve and its price
rises). When the curve inverts, both effects reverse and duration is a
carry-negative trade — you're paid short rates while owning a bond whose
yield is *below* what you'd earn in cash. References:

  - Fama, E. F. & Bliss, R. R. (1987), "The Information in Long-Maturity
    Forward Rates" — forward-spot spreads predict excess bond returns
    over 1-5 year horizons.
  - Cochrane, J. H. & Piazzesi, M. (2005), "Bond Risk Premia" — a single
    linear combination of forward rates captures ~40% of the variation in
    one-year-ahead excess bond returns.
  - Ilmanen, A. (2011), "Expected Returns", ch. 9 — the term-premium
    literature synthesized for practitioners; the curve-slope proxy is
    the standard cheap timing signal.

Why the raw slope isn't enough
------------------------------
The absolute level of ``10y - 3m`` mixes two effects: a regime-invariant
premium (has the market compressed or expanded curves?) and a
level-conditional signal (100 bps is *steep* in 2005 when the curve was
inverting, but *flat* in 1994 when 300 bps was typical). Z-scoring the
slope over a trailing window (default 3y = 756 daily bars) normalizes for
the regime, so the signal keys off "steeper than this asset class has been
lately" — a much cleaner proxy for the term-premium expectation shock.

Causality
---------
The rolling z-score at bar ``t`` uses only slope observations up to ``t``.
No shift is applied inside :meth:`compute` — the standard
``run_experiment`` / ``VectorEngine`` pipeline shifts the returned weights
by one bar before applying them, and the truncation-invariance gate will
FAIL any factor that peeks at the future. Kept in line with the rest of
``quant.alpha``.

What is intentionally NOT here
------------------------------
- Cochrane-Piazzesi's full 5-forward regression. The raw slope is the
  robust, "one-input" proxy; the CP factor has better sample fit but
  needs the full forward curve (only 3m + 10y are committed under
  ``market_data/macro``) and is unstable out-of-sample. Adding it would
  be a P1 refinement, not the first-pass signal.
- A "credit slope" analogue for HYG. High-yield ETFs are dominated by
  credit spread, not duration; the term-slope signal still works on them
  but its magnitude is diluted. That's an empirical robustness check for
  the e2e, not something to fold into the factor.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor


class TermSlopeCarry(Factor):
    """Rolling z-score of an exogenous yield-curve slope.

    Parameters
    ----------
    slope : pandas.Series
        The raw term-slope time series (e.g. ``UST10Y - UST3M`` in percent
        annualized), indexed by tz-aware date. Reindexed & forward-filled
        onto the bars index in :meth:`compute`.
    z_window : int, default 756
        Trailing window (in bars) for the rolling mean/std of the slope.
        756 daily bars ≈ 3 years of trading days. Values below 20 are
        rejected — a shorter window makes the z-score noise-dominated.
    z_min_periods : int, default 252
        Minimum observations required before the rolling z-score returns
        a non-NaN value. 252 = one year of daily data. Set below
        ``z_window`` so the signal warms up during the first ``z_window``
        bars rather than staying NaN for the whole window.
    """

    def __init__(
        self,
        slope: pd.Series,
        z_window: int = 756,
        z_min_periods: int = 252,
    ) -> None:
        if z_window < 20:
            raise ValueError(f"z_window must be >= 20, got {z_window}")
        if z_min_periods < 2:
            raise ValueError(f"z_min_periods must be >= 2, got {z_min_periods}")
        if z_min_periods > z_window:
            raise ValueError(f"z_min_periods ({z_min_periods}) must be <= z_window ({z_window})")
        if not isinstance(slope, pd.Series):
            raise TypeError(f"slope must be a pandas Series, got {type(slope).__name__}")
        self.slope = slope.astype(float).sort_index()
        self.z_window = int(z_window)
        self.z_min_periods = int(z_min_periods)
        self.name = f"term_slope_z_{z_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        idx = bars["ts"] if "ts" in bars.columns else bars.index
        idx = pd.DatetimeIndex(idx)
        # Align the slope onto the bars calendar. ffill forward-carries the last
        # known slope on a bond-holiday when the ETF trades but the yield print
        # is stale; that's the standard practitioner treatment and is causal
        # (we never pull a future slope back onto an earlier bar).
        aligned = self.slope.reindex(self.slope.index.union(idx)).sort_index().ffill()
        aligned = aligned.reindex(idx)
        mean = aligned.rolling(self.z_window, min_periods=self.z_min_periods).mean()
        std = aligned.rolling(self.z_window, min_periods=self.z_min_periods).std(ddof=0)
        z = (aligned - mean) / std.replace(0.0, pd.NA)
        z.index = pd.RangeIndex(len(z)) if "ts" in bars.columns else idx
        return z.astype(float)


def build_term_slope(long_yield: pd.Series, short_yield: pd.Series) -> pd.Series:
    """Term slope = ``long_yield - short_yield`` on the intersection of dates.

    A thin helper so callers (research scripts, the ``BondCarryTiming`` strategy)
    build the slope the same way, keeping the units and the join semantics in one
    place. Yields are treated as levels — mixing percent and decimals across the
    two legs would silently poison the z-score, so the caller is responsible for
    unit consistency (both in percent, both in bp, whatever). Non-overlapping
    dates drop out.
    """
    if not isinstance(long_yield, pd.Series):
        raise TypeError("long_yield must be a pandas Series")
    if not isinstance(short_yield, pd.Series):
        raise TypeError("short_yield must be a pandas Series")
    lo = long_yield.astype(float).sort_index()
    sh = short_yield.astype(float).sort_index()
    joined = pd.concat({"long": lo, "short": sh}, axis=1).dropna()
    return (joined["long"] - joined["short"]).rename("term_slope")
