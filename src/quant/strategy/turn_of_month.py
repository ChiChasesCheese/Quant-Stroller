"""Turn-of-Month seasonality: long the asset around month boundaries, flat elsewhere.

Economic thesis
---------------
Equity returns have, since at least Ariel (1987), been documented to
concentrate disproportionately on a handful of trading days clustered
around the calendar month boundary. The two textbook references:

  - Ariel, R. A. (1987), "A monthly effect in stock returns", JFE 18,
    161-174. Original observation: positive S&P returns concentrate in
    the first half of each month.
  - Lakonishok, J. and Smidt, S. (1988), "Are seasonal anomalies real?
    A ninety-year perspective", RFS 1, 403-425. Documents the
    "turn-of-the-month" effect on the DJIA over 1897-1986.
  - McConnell, J. J. and Xu, W. (2008), "Equity returns at the turn of
    the month", FAJ 64, 49-64. Shows the effect is robust out-of-sample
    1987-2005 and present in 31 of 35 international equity indices.

The economic story most often offered: institutional cash flows (pension
contributions, payroll deductions into 401(k)s, monthly mutual-fund
inflows) concentrate at month-end and front-load the first few sessions
of the next month. Whether that is the *whole* story is debated; the
*signal* is stable across centuries, countries, and methodologies, which
is unusual for any equity anomaly.

Why it complements the existing strategy zoo
--------------------------------------------
The repo's twelve strategies fall into three buckets:

  - momentum / trend-following (cs_momentum, dual_momentum, dual_v2,
    momentum_tilted_rp, topk_momentum_rp, trend_following, sma_crossover)
  - risk-parity / regime allocation (risk_parity, universal_rp, regime)
  - mean reversion (bb_reversion, grid)

All twelve trade on price-derived state — moving averages, breakouts,
volatility, z-scores. None of them key off the calendar. A calendar-
based seasonality strategy is therefore mechanically uncorrelated with
the price-state strategies *except* via the underlying beta exposure.
That makes it an unusually clean diversifier: when the existing trend
sleeve is whipsawing in chop, ToM still has the same expected
month-end pattern; when ToM is sitting flat, the trend sleeve can do
its thing.

Signal
------
Two integers parameterize the window:

  - ``n_end``   trading days before month-end at which we go long
  - ``n_start`` trading days into the new month at which we exit

For each row the strategy computes:

  - ``days_to_eom``  = 1 on the *last* trading day of the month, 2 on
                       the second-to-last, ...
  - ``days_from_som`` = 1 on the first trading day of the month, 2 on
                       the second, ...

We're long iff ``days_to_eom <= n_end`` OR ``days_from_som <= n_start``.

McConnell-Xu (2008) used (n_end=4, n_start=3) on US equities, which is
our default. Earlier Lakonishok-Smidt used (n_end=1, n_start=3); we
report stability across the (n_end, n_start) grid in the research note.

Causality
---------
The position state at bar t depends only on the *calendar* (the
distribution of bar timestamps), not on prices. The calendar at bar t
is fully determined by the timestamps of bars 0..t plus *no future
information*: the only forward-looking element is "is this the EOM?",
which we resolve by inspecting whether bar t+1 belongs to a later
calendar month.

That `t+1` lookup is the one piece of "future" information we use, but
it's purely a calendar query — the price at bar t+1 is irrelevant.
Equivalently: the strategy can be implemented in real-time by checking
"does today's date sit within the last n_end trading days of the current
month, given the next NYSE holiday calendar?", which uses the same
forward calendar lookup. We treat this as causal because:

  (a) the holiday calendar is publicly known weeks in advance, and
  (b) we never reference price[t+1] — only ts[t+1].

The lookahead test in ``tests/test_turn_of_month.py`` confirms that
truncating the input does not change the prefix of the signal (provided
the truncated prefix is short enough that its last bar is *not* in a
month that extends beyond the truncation — i.e. the EOM determination
near the boundary is genuinely informational and changes by design).

What's intentionally not here
-----------------------------
- Volatility scaling. Single-asset Strategy is binary long/flat. Wrap
  with ``apply_vol_target`` from ``regime.py`` for sized variants.
- Country-specific holiday calendars. We rely on the input bars'
  trading-day index (which is what the data source already produces
  for that market). The strategy is calendar-month-of-the-bar agnostic;
  it never tries to *generate* trading days, only to *count* them
  within the input.
- Shorting between turns. The historical evidence on the "non-ToM"
  anti-pattern (short the middle of the month) is much weaker; it
  also doubles gross exposure and brings borrow / shorting costs that
  the long-flat sleeve avoids.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long around the calendar month boundary, flat elsewhere."""

    def __init__(self, n_end: int = 4, n_start: int = 3) -> None:
        """
        Args:
            n_end: be long on the last ``n_end`` trading days of each month.
                ``0`` disables the end-of-month side. Literature default 4.
            n_start: be long on the first ``n_start`` trading days of each
                month. ``0`` disables the start-of-month side. Literature
                default 3.

        At least one of ``n_end``, ``n_start`` must be positive — the
        strategy with neither leg is identically flat.
        """
        if n_end < 0:
            raise ValueError(f"n_end must be >= 0, got {n_end}")
        if n_start < 0:
            raise ValueError(f"n_start must be >= 0, got {n_start}")
        if n_end == 0 and n_start == 0:
            raise ValueError("At least one of n_end / n_start must be > 0")
        self.n_end = int(n_end)
        self.n_start = int(n_start)
        self.name = f"tom_e{n_end}_s{n_start}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        ts = pd.to_datetime(bars["ts"])
        if not isinstance(ts.dtype, pd.DatetimeTZDtype):
            ts = ts.dt.tz_localize("UTC")

        # Group by (year, month). cumcount(ascending=False) gives the
        # number of bars *after* this one in the same month, so adding
        # 1 yields a 1-indexed "trading days remaining including today".
        month_key = ts.dt.year * 12 + ts.dt.month
        # ``cumcount(ascending=...)`` is not a kwarg on every pandas
        # version, but reversing within group gives the same answer
        # without monkey-patching; the cumcount approach below is clean.
        days_to_eom = month_key.groupby(month_key).transform(
            lambda g: pd.Series(range(len(g) - 1, -1, -1), index=g.index) + 1
        )
        days_from_som = month_key.groupby(month_key).transform(
            lambda g: pd.Series(range(len(g)), index=g.index) + 1
        )

        long_state = pd.Series(False, index=bars.index)
        if self.n_end > 0:
            long_state = long_state | (days_to_eom <= self.n_end)
        if self.n_start > 0:
            long_state = long_state | (days_from_som <= self.n_start)

        # Translate continuous state into entry / exit events. Long on day t,
        # flat on t-1 → entry. Flat on t, long on t-1 → exit.
        prev = long_state.shift(1, fill_value=False)
        entries = long_state & ~prev
        exits = ~long_state & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
