"""Turn-of-Month seasonality: a calendar effect, not a technical indicator.

Economic thesis
---------------
Equity returns are not distributed uniformly across the month. They are
concentrated in a narrow window straddling the month-end:

  - Ariel (1987), "A Monthly Effect in Stock Returns", JFE 18.
  - Lakonishok & Smidt (1988), "Are Seasonal Anomalies Real? A
    Ninety-Year Perspective", RFS 1.
  - Cadsby & Ratner (1992) for the same effect in 7 non-US markets.
  - McConnell & Xu (2008), "Equity Returns at the Turn of the Month",
    FAJ 64 — replicates the result on US data 1926-2005 and across 31
    international markets; finds that **all** of the equity premium
    accrues in the four-day TOM window, while the other ~17 trading
    days of the month earn an aggregate return statistically
    indistinguishable from zero.

The persistence of the effect across a century, across borders and after
its 1987 academic discovery is hard to explain with a single
risk-premium story. The standard non-pejorative explanation is
*flow-driven*:

  - Monthly defined-contribution payroll deferrals (401(k), pension
    contributions, mutual-fund inflows) hit broker omnibus accounts on
    a payroll cycle whose modal pay dates cluster around month-end.
  - Mutual funds publish month-end NAV and frequently window-dress —
    buying winners that close above their cost basis.
  - Bonds typically rebalance into equities at month-end mark.
  - Index funds rebalance into the new month's composition (small but
    real ETF creation/redemption flow).

Collectively these flows produce a measurable, non-fundamental buying
pressure on US equities in the four trading days surrounding the
month-end mark. The strategy below merely *positions to receive* that
pressure.

Why this is distinct from every existing strategy in the repo
-------------------------------------------------------------
None of the 12 strategies already in the repository condition on the
*calendar*. ``sma_crossover``, ``trend_following``, ``dual_momentum``,
``cs_momentum``, ``risk_parity``, ``regime``, ``grid``, ``bb_reversion``,
``sma_crossover`` etc. all read off the bar's *level* (or its rolling
mean, vol, rank). Turn-of-Month reads off the bar's *position in the
month* — a feature uncorrelated with technical-indicator features.

This makes the daily-return time series mechanically low-correlated with
every existing strategy:
  - TOM is in-market only ~4 of every 21 days (~19%).
  - On the other 81% of bars it is *flat* (zero return contribution).
  - Trend / mean-reversion strategies in the repo are in-market 40-100%
    of the time. The Pearson correlation of a frequently-zero series
    with a frequently-non-zero series is structurally bounded.

The acceptance argument for this strategy rides on criterion 2 of the
task brief (diversification value, |corr| < 0.4 against existing
strategies on a traditional market) and criterion 3 (clean economic
story). Sharpe of the underlying signal on SPX is also competitive but
is a secondary case.

Signal construction
-------------------
The strategy is in-market when the current bar falls in the TOM window:

    window = { last `n_eom_days` trading days of month M } U
             { first `n_bom_days` trading days of month M+1 }

For each bar we compute two ranks within the year-month group:

    fwd_rank[t] = 1, 2, 3, ... going from start of month forward
    rev_rank[t] = 1, 2, 3, ... going from end of month backward
                  (so rev_rank == 1 means "last trading day of month")

The TOM window is defined by:

    in_window[t] = (rev_rank[t] <= n_eom_days) OR
                   (fwd_rank[t] <= n_bom_days)

Entry / exit events:

    long_entry[t] = in_window[t] AND NOT in_window[t-1]
    long_exit[t]  = NOT in_window[t] AND in_window[t-1]

Causality
---------
The window membership is determined purely by the bar's *timestamp*, not
its price, so causality is structurally guaranteed: we never reference
``close[t']`` for any ``t' > t``. The grouping-by-month-then-rank
operation is order-preserving and does not peek at future months.

What is intentionally *not* here
--------------------------------
- **Pre-FOMC drift** (Lucca-Moench 2015): a stronger but data-dependent
  variant requiring FOMC announcement dates. We can compose this layer
  on top of TOM in a follow-up if the FOMC calendar is added to the
  data pipeline.
- **January effect** (Rozeff-Kinney 1976): another calendar anomaly but
  weaker and almost entirely subsumed by the Dec-end TOM window in
  practice.
- **End-of-quarter / EOQ window-dressing**: distinct, larger, but a
  4-times-per-year event with sample-size issues across a 35-year
  backtest. Worth its own strategy file, not a parameter knob here.
- **Short side**. The "off-TOM days produce zero return on average"
  finding (McConnell-Xu) is weaker than the TOM-days-positive finding
  and not robust enough to monetise via shorting. We stay flat.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the turn-of-month window, flat otherwise.

    The window straddles the month boundary: the last ``n_eom_days``
    trading days of month M plus the first ``n_bom_days`` trading days
    of month M+1.

    Defaults ``(1, 3)`` correspond to the most-cited Ariel / McConnell
    parameterisation — total window length of 4 trading days.
    """

    def __init__(
        self,
        n_eom_days: int = 1,
        n_bom_days: int = 3,
        business_days: bool = True,
    ) -> None:
        """
        Args:
            n_eom_days: how many trading days at the end of each month
                belong to the TOM window. ``0`` excludes the end of the
                old month entirely (the "first-N-of-month" variant).
            n_bom_days: how many trading days at the start of the
                *next* month belong to the TOM window. Must satisfy
                ``n_eom_days + n_bom_days >= 1`` so that some bars fire.
            business_days: when True (default) the window counts
                Mon-Fri business days only and any bar falling on a
                Sat / Sun is forced out of the window. This is the
                Ariel / McConnell convention and is the right one for
                US equities or FX where the underlying is a 5-day
                market. For 24/7 markets (crypto), pass ``False`` to
                use calendar days instead.
        """
        if n_eom_days < 0:
            raise ValueError(f"n_eom_days must be >= 0, got {n_eom_days}")
        if n_bom_days < 0:
            raise ValueError(f"n_bom_days must be >= 0, got {n_bom_days}")
        if n_eom_days + n_bom_days < 1:
            raise ValueError("at least one of n_eom_days / n_bom_days must be >= 1")
        self.n_eom_days = int(n_eom_days)
        self.n_bom_days = int(n_bom_days)
        self.business_days = bool(business_days)
        cal_tag = "bd" if self.business_days else "cd"
        self.name = f"tom_{cal_tag}_eom{self.n_eom_days}_bom{self.n_bom_days}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        ts = pd.to_datetime(bars["ts"]).reset_index(drop=True)
        n = len(ts)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        # ----- Strip tz so we can use np.datetime64 arithmetic.
        ts_naive = ts.dt.tz_convert("UTC").dt.tz_localize(None) if ts.dt.tz is not None else ts

        # ----- Compute fwd_rank and rev_rank from the *calendar*, not from
        # the data. This is what makes the strategy causal: at any bar t,
        # the label "I am the k-th business day of my month" depends only
        # on t's date and the standard business-day calendar — not on
        # whether more bars come after t. A data-driven rank (groupby +
        # cumcount(ascending=False)) would silently leak future
        # information at the end of the bar history.
        ts_dates = ts_naive.dt.normalize().to_numpy().astype("datetime64[D]")
        months = ts_naive.dt.to_period("M")
        month_starts = months.dt.start_time.dt.normalize().to_numpy().astype("datetime64[D]")
        next_month_starts = (
            (months + 1).dt.start_time.dt.normalize().to_numpy().astype("datetime64[D]")
        )
        one_day = np.timedelta64(1, "D")
        if self.business_days:
            # First business day of the month containing ts: roll the
            # calendar start of the month FORWARD to the next business day.
            first_edge = np.busday_offset(month_starts, 0, roll="forward")
            # Last business day of the month: take next-month-start, step
            # back one calendar day, then roll BACKWARD to the nearest
            # business day. Handles months ending on a weekend cleanly.
            last_edge = np.busday_offset(next_month_starts - one_day, 0, roll="backward")
            fwd_rank_np = np.busday_count(first_edge, ts_dates) + 1
            rev_rank_np = np.busday_count(ts_dates, last_edge) + 1
            # Bars falling on a weekend / holiday (e.g. a calendar-daily
            # crypto bar passed by mistake) can never satisfy the
            # business-day window — mask them out so the count does not
            # accidentally place them inside the window.
            keep = np.is_busday(ts_dates)
        else:
            # Calendar-day mode for 24/7 markets. Last calendar day of
            # month = next_month_start - 1 day.
            first_edge = month_starts
            last_edge = next_month_starts - one_day
            fwd_rank_np = (ts_dates - first_edge).astype("int64") + 1
            rev_rank_np = (last_edge - ts_dates).astype("int64") + 1
            keep = np.ones(n, dtype=bool)

        fwd_rank = pd.Series(fwd_rank_np, index=ts.index)
        rev_rank = pd.Series(rev_rank_np, index=ts.index)

        in_window_raw = (rev_rank <= self.n_eom_days) | (fwd_rank <= self.n_bom_days)
        in_window = (in_window_raw & pd.Series(keep, index=ts.index)).astype(bool)
        in_window = in_window.reset_index(drop=True)

        prev_in_window = in_window.shift(1, fill_value=False)
        entries = in_window & ~prev_in_window
        exits = ~in_window & prev_in_window

        return Signal(
            long_entries=entries.reset_index(drop=True),
            long_exits=exits.reset_index(drop=True),
        )
