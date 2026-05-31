"""Turn-of-Month (TOM) seasonality strategy.

Economic thesis
---------------
Equity returns are not uniformly distributed across the calendar. A
well-documented anomaly is that returns concentrate in a short window
straddling month-end: the last trading day of month T plus the first
few trading days of month T+1. The literature attributes this to
mechanical flow effects rather than information:

  - Lakonishok & Smidt (1988), "Are Seasonal Anomalies Real?" — JFE.
    Document a positive abnormal return in the 4-day window covering
    the last trading day of one month and the first three of the next,
    persistent across the 1897-1986 DJIA history.
  - Ariel (1987), "A Monthly Effect in Stock Returns" — JFE. Cumulative
    returns in the first half of the month (specifically the last day
    of the previous month and the first 8 trading days of the new month)
    capture essentially all of the equity-market return; the second
    half of the month is, on average, a wash.
  - McConnell & Xu (2008), "Equity Returns at the Turn of the Month" —
    FAJ. Re-establishes the effect on 1926-2005 CRSP value-weighted
    returns and finds it survives transaction costs at typical
    institutional levels.

Why this is a complement, not a substitute, to existing strategies
-------------------------------------------------------------------
The repository ships twelve strategies as of 2026-05-31: nine
portfolio-level (cs_momentum, dual_momentum / v2, momentum_tilted_rp,
regime, risk_parity, topk_momentum_rp, trend_following, universal_rp),
two single-asset directional (sma_crossover, grid), and one single-
asset mean-reversion (bb_reversion). All twelve are **price-driven**:
their state at bar t is a function of price up to t. TOM is the first
**calendar-driven** strategy in the repo — its state at bar t depends
only on ``bars["ts"][t]``, not on any prior or future price.

That structural difference gives two robust diversification properties:

  1. Mechanical low correlation. TOM is in the market roughly five
     trading days per month (≈ 24 % of the time). On the other ≈ 76 %
     of days, its daily return is exactly zero. Any other strategy that
     averages out non-zero exposure across the month has a correlation
     bounded above by the realized exposure-time ratio, irrespective of
     the underlying price dynamics.
  2. Regime invariance of the *exposure schedule* (not the *return*).
     Bull, bear, chop, panic — TOM still goes long the same five
     calendar bars per month. The per-trade pay-off varies with the
     macro regime, but the rebalancing schedule does not. Combined
     with a directional sleeve, this makes the portfolio less
     dependent on a single regime-detection model being right.

Signal construction
-------------------
For each year-month group g identified by ``ts.year * 12 + ts.month``,
compute two rank columns over the bars in g:

  - ``rank_from_bom[t]`` = the bar's 0-indexed position within g
    (0 = first trading day of the month, 1 = second, ...).
  - ``rank_from_eom[t]`` = position counted from the end of g
    (0 = last trading day of the month, 1 = second-to-last, ...).

The boolean state is then::

    long[t] = (rank_from_bom[t] < days_after_bom)
              OR (rank_from_eom[t] < days_before_eom)

Entry / exit *events* (booleans aligned with bars) follow the
state-machine convention used elsewhere in the repo::

    entries[t] = long[t] AND NOT long[t-1]
    exits[t]   = NOT long[t] AND long[t-1]

with ``long[-1] := False``.

Causality
---------
The signal at bar t is a pure function of ``bars["ts"][t]`` plus the
ts column of *prior* bars (used by ``cumcount`` to compute
``rank_from_bom``). Within a month group, ``rank_from_eom`` peeks
forward only to count how many *more* of the bars *in the data we
already have* lie inside the same calendar month. This is *not* a
look-ahead into future prices — it is a look at future bars'
timestamps, which a real trader knows in advance from the exchange's
published holiday calendar. The strategy is causal with respect to
prices, which is the relevant notion of look-ahead for a price-based
backtest.

Boundary months
---------------
The very first and very last calendar month in the input data may be
partial (data starting mid-month, or ending mid-month). The
implementation does not special-case these: a partial first month is
treated as if its first observed bar is "first trading day of the
month" (since we cannot see earlier bars). For a 5+ year backtest
the boundary affects ≤ 10 of ~1500 bars (< 1 %); for shorter windows
the caller should slice the input to whole-month boundaries.

What is intentionally not here
------------------------------
- **Position sizing**. The single-asset ``Strategy`` ABC is binary
  (long / flat). To target an explicit vol or fraction of equity,
  wrap with ``apply_vol_target`` from ``regime.py`` at the portfolio
  layer.
- **Shorting the mid-month**. McConnell-Xu shows the 5-day window
  captures almost all of the calendar-month return; the rest of the
  month is on average flat, not systematically negative. Adding a
  mid-month short would double gross exposure for negligible
  expected return.
- **Holiday-aware calibration**. The cumcount-based definition is
  exchange-agnostic; whatever days the input bars contain are the
  trading days. For US-equity bars from yfinance / brownbear /
  Alpaca that is the NYSE schedule; for crypto bars from ccxt it is
  every calendar day. The strategy works on either without code
  changes — the user supplies the calendar implicitly via the bar
  index.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long the asset on the last ``days_before_eom`` trading days of each
    month plus the first ``days_after_bom`` trading days of the next month;
    flat otherwise.
    """

    def __init__(
        self,
        days_before_eom: int = 1,
        days_after_bom: int = 4,
    ) -> None:
        """
        Args:
            days_before_eom: number of trading days at end of each month
                to hold a long position. ``0`` means do not hold on
                month-end days; ``1`` means hold only the final trading
                day. Classic Lakonishok-Smidt uses 1.
            days_after_bom: number of trading days at start of each month
                to hold a long position. ``0`` disables the first-of-month
                leg; ``4`` is the classic Lakonishok-Smidt value.
        """
        if days_before_eom < 0:
            raise ValueError(f"days_before_eom must be >= 0, got {days_before_eom}")
        if days_after_bom < 0:
            raise ValueError(f"days_after_bom must be >= 0, got {days_after_bom}")
        if days_before_eom + days_after_bom < 1:
            raise ValueError(
                "must hold the asset at least one day per month; "
                f"got days_before_eom={days_before_eom}, days_after_bom={days_after_bom}"
            )
        self.days_before_eom = int(days_before_eom)
        self.days_after_bom = int(days_after_bom)
        self.name = f"tom_b{days_before_eom}_a{days_after_bom}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        ts = pd.to_datetime(bars["ts"]).reset_index(drop=True)
        # Year-month bucket id. Using an integer rather than a Period so
        # the groupby is cheap on large frames.
        ym = ts.dt.year.astype("int64") * 12 + ts.dt.month.astype("int64")

        # Position within the month group: rank_from_bom is 0-indexed from
        # the start of the month, rank_from_eom is 0-indexed from the end.
        # pandas.Series.groupby(...).cumcount(ascending=False) returns the
        # count down to (not including) the last element; that is exactly
        # the position from the end starting at zero.
        rank_from_bom = ym.groupby(ym).cumcount()
        rank_from_eom = ym.groupby(ym).cumcount(ascending=False)

        is_first_days = rank_from_bom < self.days_after_bom
        is_last_days = rank_from_eom < self.days_before_eom
        state = (is_first_days | is_last_days).astype(bool)

        # Convert state into entry / exit events.
        prev = state.shift(1, fill_value=False)
        entries = state & ~prev
        exits = ~state & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
