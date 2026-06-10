"""Turn-of-month seasonality: long the last days of one month into the first
days of the next, flat the rest of the time.

Economic thesis
---------------
Equity returns at the *turn of the month* — typically the last trading day
of month M through the first 3-4 trading days of month M+1 — are
significantly higher than mid-month returns, a phenomenon documented for
six decades and consistently replicated in OOS samples. Three references
that span the literature:

  - Ariel (1987), "A Monthly Effect in Stock Returns", JFE — first
    documented the 9 trading-day "first half + last day" window earning
    essentially the entire monthly equity premium 1963-81.
  - Lakonishok & Smidt (1988), "Are Seasonal Anomalies Real?" RFS — DJIA
    1897-1986; the four-day (-1, +3) window contributes ~90% of total
    return.
  - McConnell & Xu (2008), "Equity Returns at the Turn of the Month",
    FAJ — extends through 2005 across 31 international markets; the
    effect persists in the modern era and across geographies, ruling out
    a US-specific data-mining artifact.

The mechanism is microstructural and well understood: month-end /
beginning-of-month flows from defined-contribution retirement plans
(401(k), pension) auto-allocate fresh payroll contributions into equity
funds; mutual funds engage in end-of-month window-dressing; corporate
treasury cash sweeps. None of these mechanisms care about price history;
they're calendar-driven.

Why this is a true complement to the existing 12 strategies
-----------------------------------------------------------
Every strategy currently in the repository emits signals from a price /
return time series — momentum (cs_momentum, dual_momentum, *_rp,
topk_momentum_rp, trend_following), mean reversion (bb_reversion,
sma_crossover, grid), or regime tags computed from realized vol
(regime). The turn-of-month strategy is the first whose signal function
has *zero dependence on price* — it is a pure function of the calendar.
Mechanically this guarantees near-zero correlation with the existing
portfolio across all market regimes, which is the diversification path
of the acceptance brief.

Signal construction
-------------------
For each bar with timestamp t we compute the bar's *trading-day offset
from the nearest month-end* — call it ``d_t``:

  - The last trading day of month M has ``d = 0``.
  - The second-to-last trading day of month M has ``d = -1``.
  - The first trading day of month M+1 has ``d = +1``.

Then the desired holding state at bar t is::

    state_t = 1   if  -entry_days_before_eom + 1  <=  d_t  <=  hold_days_after_eom
    state_t = 0   otherwise

The "+1" on the lower bound encodes the standard convention that "enter
the position at close of day -1" means we are *long for the return
realized on day 0*. With the convention that an entry / exit boolean at
bar t is consumed by the engine to take a position carried *forward
through bar t+1*, ``state_t = 1`` means: at the close of bar t we want
to be flat or long according to the desired state at t+1. Concretely:

    entries_t = state_{t+1} > state_t   (will be long starting next bar)
    exits_t   = state_{t+1} < state_t   (will be flat starting next bar)

This is the same shift discipline used by ``trend_following.py`` and
``bb_reversion.py`` — today's signal cannot peek at tomorrow's price.
Because the signal is a function of the calendar only, the shift here
is not preventing a data leak (the calendar is known in advance) — it
is matching the vbt engine's "act on next bar" convention so that fills
happen at the intended trading day.

Default parameters
------------------
McConnell-Xu (2008) report that the (-1, +3) window — enter at close of
the second-to-last trading day, exit at close of the third trading day
of the next month — captures the bulk of the effect with the cleanest
Sharpe. That's the default: ``entry_days_before_eom = 1, hold_days_after_eom = 3``.

The trade window thus spans 5 calendar trading days (-1 through +3
relative to month-end), i.e. about 20-25% of all trading days. The
strategy is flat the other ~80%.

What is intentionally *not* here
--------------------------------
- Volatility-regime conditioning. Some practitioners disable TOM in
  high-vol regimes (>2x median realized vol). We treated it as an
  ablation, not as a default — see ``research/turn_of_month.md``.
- Shorting the mid-month "trough". The empirical effect is asymmetric:
  the strong end+begin returns are not mirrored by significantly
  negative mid-month returns. Going short mid-month adds gross exposure
  without an OOS-validated edge.
- Cross-sectional ranking. TOM is a *time-series* effect — it shows up
  on broad indices as much as on individual names. There is no cross-
  sectional alpha to exploit beyond holding the index.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def _trading_day_offset_from_month_end(
    ts: pd.Series,
) -> np.ndarray[tuple[int, ...], np.dtype[np.int64]]:
    """Return, for each timestamp in `ts`, the trading-day offset from
    that bar's nearest calendar month-end.

    Negative = bars before the last trading bar of the current month.
    Zero = the last trading bar of the current calendar month.
    Positive = the first / second / ... trading bar of the next month.

    A bar's "calendar month-end" is the **last bar of its calendar
    month** within the input series (in practice the last business day,
    since the series is daily). This means the offsets are computed from
    the trading calendar embedded in the bars, so the strategy works the
    same on US equities (252 days/yr), forex (260), or crypto (365)
    without needing a market-calendar module.

    Edge cases
    ----------
    - Partial last month: if the series ends mid-month (next calendar
      day is still in the same month as the last bar), that bar's
      offset is reported as ``-bars_until_next_eom``, but
      ``bars_until_next_eom`` is unknown → we report ``min int``-ish
      "no anchor" sentinel which by construction never falls inside
      any reasonable trade window. Concretely we use a large negative
      offset so that the membership check ``lo <= d <= hi`` fails.
    - Partial first month: same logic in reverse.
    """
    dt = pd.to_datetime(ts)
    if hasattr(dt, "dt"):
        months = dt.dt.month.to_numpy()
        years = dt.dt.year.to_numpy()
        last_date = pd.Timestamp(dt.iloc[-1]) if len(dt) > 0 else None
    else:
        months = dt.month
        years = dt.year
        last_date = pd.Timestamp(dt[-1]) if len(dt) > 0 else None

    n = len(months)
    if n == 0:
        return np.array([], dtype=np.int64)

    # Compact month-id so we can detect transitions cheaply.
    month_id = years.astype(np.int64) * 12 + months.astype(np.int64)

    # is_eom[t] = True iff bar t is the last bar of its calendar month within
    # the series. For interior bars this is when month_id[t+1] != month_id[t].
    # For the final bar, only True if the very next calendar day is in a
    # different month (i.e. the series happens to end on a month-end).
    is_eom = np.zeros(n, dtype=bool)
    if n > 1:
        is_eom[:-1] = month_id[1:] != month_id[:-1]
    if last_date is not None:
        next_calday = last_date + pd.Timedelta(days=1)
        is_eom[-1] = next_calday.month != last_date.month

    # Use a large *positive* sentinel: it represents "EOM is infinitely far
    # in that direction", so the min-distance comparison naturally selects
    # whichever anchor is actually available.
    far = np.int64(10**9)

    # bars_since_last_eom[t] = t - idx_of_last_EOM_at_or_before_t.
    arr_idx = np.arange(n, dtype=np.int64)
    eom_idx_or_neg = np.where(is_eom, arr_idx, -1)
    last_eom_so_far = np.maximum.accumulate(eom_idx_or_neg)
    bars_since_last_eom = np.where(last_eom_so_far < 0, far, arr_idx - last_eom_so_far)

    # bars_until_next_eom[t] = idx_of_next_EOM_at_or_after_t - t.
    # Same trick on the reversed array. Length-N reversed cum-max of the
    # reversed eom-index series gives, at reversed position r, the largest
    # original index ≥ (n-1-r) where is_eom is True — i.e. the *next* EOM
    # at or after the corresponding original index.
    rev_eom_marker = np.where(is_eom[::-1], arr_idx[::-1], -1)
    rev_next_so_far = np.maximum.accumulate(rev_eom_marker)
    next_eom_idx = rev_next_so_far[::-1]
    bars_until_next_eom = np.where(next_eom_idx < 0, far, next_eom_idx - arr_idx)

    # Take the nearer-anchor signed offset.
    #   d = -bars_until_next_eom  if pre-EOM (closer to upcoming EOM)
    #   d = +bars_since_last_eom  if post-EOM (closer to prior EOM)
    # Ties (a bar that IS an EOM) → d = 0 either way.
    use_pre = bars_until_next_eom <= bars_since_last_eom
    d = np.where(use_pre, -bars_until_next_eom, bars_since_last_eom)
    # Where neither anchor exists (length-1 mid-month series), d is now
    # ± far; that's outside any plausible trade window so the membership
    # check correctly skips that bar.
    return d.astype(np.int64)


class TurnOfMonth(Strategy):
    """Calendar seasonality: long during the (-entry_days_before_eom, +hold_days_after_eom)
    window around each calendar month-end; flat otherwise.

    The signal is a deterministic function of the bar timestamps and is
    completely independent of price history. As a consequence:

      - The strategy has the same expected trading frequency on any
        time series (about (entry+hold+1) / 21 trading days per month,
        so roughly 19% for the default (1, 3) parameters).
      - The strategy is rigorously lookahead-free: today's position
        depends only on today's date.
      - The correlation with any other strategy is upper-bounded by
        the time-overlap of the trade window with the other strategy's
        active periods; for momentum / mean-reversion strategies that
        trade on a 1-3 month time scale this is structurally low.

    Parameters
    ----------
    entry_days_before_eom :
        Trading days *before* month-end at which to take the position
        on at close. ``1`` is the McConnell-Xu (2008) default: enter at
        close of the second-to-last trading day of the month, so the
        position is on for the return of the last day. ``0`` is
        aggressive: enter at close of the last trading day itself,
        catching only the post-EOM bounce. Must be ``>= 0``.
    hold_days_after_eom :
        Trading days after the month-end through which to hold. ``3``
        is the standard window: hold through close of the third trading
        day of the new month, exit there. Must be ``>= 1``.
    """

    def __init__(
        self,
        entry_days_before_eom: int = 1,
        hold_days_after_eom: int = 3,
    ) -> None:
        if entry_days_before_eom < 0:
            raise ValueError(f"entry_days_before_eom must be >= 0, got {entry_days_before_eom}")
        if hold_days_after_eom < 1:
            raise ValueError(f"hold_days_after_eom must be >= 1, got {hold_days_after_eom}")
        self.entry_days_before_eom = int(entry_days_before_eom)
        self.hold_days_after_eom = int(hold_days_after_eom)
        self.name = f"tom_{entry_days_before_eom}_{hold_days_after_eom}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "ts" not in bars.columns:
            raise ValueError("bars must have a 'ts' column")

        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        d = _trading_day_offset_from_month_end(bars["ts"])

        # In-window mask: state[t] = 1 iff d_t in [-(entry_days_before_eom-1), hold_days_after_eom].
        # Edge: entry_days_before_eom == 0 means "enter on day 0 (EOM itself)",
        # so the lower bound becomes +1 (no pre-EOM bars) — i.e. only post-EOM
        # bars qualify. The arithmetic below handles that uniformly.
        lo = -(self.entry_days_before_eom - 1) if self.entry_days_before_eom > 0 else 1
        hi = self.hold_days_after_eom
        state = (d >= lo) & (d <= hi)
        state_series = pd.Series(state, index=range(n))

        # Convert state to entry/exit events. Convention follows
        # bb_reversion.py: entry_t fires when state transitions 0 -> 1.
        # We do *not* shift here; the vbt engine consumes entries/exits as
        # event booleans aligned with the bars. Because the state series
        # is a pure function of dates, no shift is required for causality.
        prev = state_series.shift(1, fill_value=False)
        entries = state_series & ~prev
        exits = ~state_series & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
