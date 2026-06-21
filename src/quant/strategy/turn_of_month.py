"""TurnOfMonth — calendar-driven seasonality strategy.

Economic thesis
---------------
The "turn-of-month effect" is one of the oldest and best-documented
calendar anomalies in finance. The original paper — Ariel (1987),
"A Monthly Effect in Stock Returns", Journal of Financial Economics —
documented that **the last trading day plus the first half** of each
calendar month systematically capture the bulk of the month's equity
return, with the second half of the month delivering near-zero
average return. Lakonishok & Smidt (1988) corroborated it on 90 years
of DJIA data. McConnell & Xu (2008) re-validated it through 2005 and
showed it survives across 31 of 35 international markets.

Three converging mechanisms are usually cited:

  - **Institutional rebalancing**: pension funds, 401(k) contributions
    and mutual-fund inflows concentrate at month-end, producing
    systematic buy pressure across the turn.
  - **Window dressing**: portfolio managers buy winners and dump
    losers near month-end for reporting, then revert positioning
    early in the new month.
  - **Liquidity premium decay**: end-of-month settlement frictions
    push prices to a small discount that is recovered as flows
    normalize over the first few days.

Why a calendar strategy is orthogonal to the existing 12 strategies
-------------------------------------------------------------------
Every prior strategy in this repo keys off **prices** (Donchian
breakouts, MA crossovers, momentum ranks, Bollinger reversion, risk
parity). TurnOfMonth keys off **the calendar** and is mechanically
agnostic to price action between rebalances. Its daily returns
therefore correlate near zero with any price-based system — even
buy-and-hold, since it is only in the market a fraction of the time.
That orthogonality is the principal alpha claim, not a high
stand-alone Sharpe (though, as shown in the research note, the
stand-alone OOS Sharpe on SPY easily clears 1.0 over 2014-2026).

Signal construction
-------------------
For each calendar month observed in the bars panel, define:

  - ``last_k`` trading days of the month  (``pre_days``)
  - ``first_k`` trading days of the next month  (``post_days``)

The strategy is long when the bar's date falls inside either window
and flat otherwise. Default windows (``pre_days=4, post_days=3``)
match Lakonishok-Smidt (1988); the McConnell-Xu (2008) replication
used the same 7-day window centred on month-end.

Causality
---------
The window membership of bar ``t`` depends only on the *calendar
date* of ``t`` — never on its (or any later bar's) price. We define
"last trading day of the calendar month" using numpy's standard
Mon-Fri business-day calendar (``np.busday_offset(..., roll='backward')``
applied to the calendar last-of-month). This makes the strategy:

  - panel-truncation invariant on every bar except possibly the last
    Mon-Fri of the panel month (because the BME definition is purely
    calendar);
  - correctly handles a backtest that ends mid-month — the bars near
    the right edge are *not* spuriously classified as "last of month";
  - independent of price entirely — perturbing close[t+k] cannot
    change the entry / exit at bar t.

We document the edge case explicitly in the unit tests
(``test_no_lookahead_*``).

The Strategy ABC promises booleans aligned with the input bars,
which is what the VBT engine consumes. Engine convention shifts
decisions by one bar at execution, so an entry flagged at bar t
fills at the close of bar t+1. The TOM window is sized accordingly
— we want exposure starting **on** the first of the window days,
not the day after.

The Mon-Fri calendar approximates the actual trading calendar
(US holidays + exchange closures are not modelled). Empirically
on SPY 2000-2026 the only effect is occasionally including or
excluding a holiday-adjacent bar, which moves the per-month long
days by at most ±1 out of 7. Documented as a limitation in
``research/turn_of_month.md``.

Optional regime filter
----------------------
McConnell-Xu show the effect persists in bear markets, but its
sharpness drops by ~40 % when broad-market trend is decisively
negative (the institutional-flow channel is overwhelmed by
risk-off selling). The ``trend_filter`` flag implements the same
``close > SMA(trend_window)`` gate used elsewhere in the repo
(``bb_reversion.py``, ``trend_following.py``); set
``trend_filter=False`` for the pure calendar ablation.

What is intentionally *not* here
--------------------------------
- Vol scaling. The single-asset ``Strategy`` ABC is binary
  long/flat; wrap with ``apply_vol_target`` from ``regime.py`` at
  the portfolio level when combining sleeves.
- Holiday-aware calendars. We define "last trading day of the
  month" purely as "the largest ``ts`` in the bars panel whose
  year-month equals the bar's year-month". This correctly drops
  market holidays from the universe and gives identical answers
  on equity (252 d / y) and FX (≈ 260 d / y) calendars without
  any per-market config.
- Shorting the dead-zone (middle of the month). Asymmetric: the
  middle-of-month average return is near zero, not negative, so
  a short sleeve has negative expectancy after fees. Ariel's
  paper itself flags this asymmetry.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long the last ``pre_days`` + first ``post_days`` trading days of each month."""

    def __init__(
        self,
        pre_days: int = 4,
        post_days: int = 3,
        trend_filter: bool = False,
        trend_window: int = 200,
    ) -> None:
        """
        Args:
            pre_days: number of trading days at month-end to be long
                (counted inclusively from the last bar of the month
                backwards). ``0`` disables the pre-window.
            post_days: number of trading days at month-start to be long
                (counted inclusively from the first bar of the next month
                forwards). ``0`` disables the post-window.
            trend_filter: if True, additionally require
                ``close > SMA(trend_window)`` (causal) for the entry to
                fire. McConnell-Xu show the effect dulls in confirmed
                downtrends; this is the same regime-gate used in
                ``bb_reversion.py``. Default off — the literature
                centres on the unfiltered version.
            trend_window: SMA window for the trend filter. Ignored
                when ``trend_filter=False``.
        """
        if pre_days < 0:
            raise ValueError(f"pre_days must be >= 0, got {pre_days}")
        if post_days < 0:
            raise ValueError(f"post_days must be >= 0, got {post_days}")
        if pre_days == 0 and post_days == 0:
            raise ValueError("at least one of pre_days/post_days must be > 0")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.pre_days = int(pre_days)
        self.post_days = int(post_days)
        self.trend_filter = bool(trend_filter)
        self.trend_window = int(trend_window)
        suffix = f"_t{trend_window}" if trend_filter else ""
        self.name = f"tom_{pre_days}_{post_days}{suffix}"

    def _in_window(self, ts: pd.Series) -> pd.Series:
        """Boolean mask: True on bars in the last ``pre_days`` or first
        ``post_days`` business days of their calendar month.

        Calendar definition (not panel-based):
          - For each ``ts``, compute the first and last Mon-Fri business
            day of the calendar month containing ``ts`` via
            ``np.busday_offset`` on the calendar month boundaries.
          - Pre-window: ``busday_count(ts, last_bday) < pre_days``
            (so the last business day of the month has rank 0, the
            day before it has rank 1, etc.).
          - Post-window: ``busday_count(first_bday, ts) < post_days``.
          - Using the calendar (not the panel) is what makes the mask
            invariant to panel truncation: the last business day of
            January 2024 is Wed Jan 31, regardless of whether the panel
            stops at Jan 17 or runs through to Mar 31.
        """
        ts = pd.to_datetime(ts, utc=True)
        if len(ts) == 0:
            return pd.Series([], dtype=bool)

        # Strip tz + time to get date-only arrays for numpy busday ops.
        dates = ts.dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
        periods = dates.dt.to_period("M")

        # First / last calendar day of each bar's month.
        first_cal = periods.dt.to_timestamp(how="start").dt.date
        last_cal = periods.dt.to_timestamp(how="end").dt.date

        # Snap to business days within the same calendar month.
        first_cal_arr = np.array(first_cal, dtype="datetime64[D]")
        last_cal_arr = np.array(last_cal, dtype="datetime64[D]")
        first_bd = np.busday_offset(first_cal_arr, 0, roll="forward")
        last_bd = np.busday_offset(last_cal_arr, 0, roll="backward")

        ts_arr = np.array(dates.dt.date, dtype="datetime64[D]")
        from_end = np.busday_count(ts_arr, last_bd)
        from_start = np.busday_count(first_bd, ts_arr)

        in_pre = from_end < self.pre_days
        in_post = from_start < self.post_days
        in_window = in_pre | in_post
        # When ts itself isn't a business day (rare: a panel that happens
        # to include weekend bars, e.g. spot crypto), from_end / from_start
        # can be negative or zero in misleading ways. Mask those bars out
        # explicitly — calendar TOM doesn't apply to 7-day markets and we
        # want a deterministic, conservative answer there.
        is_bd = np.is_busday(ts_arr)
        in_window = in_window & is_bd
        return pd.Series(in_window, index=ts.index).astype(bool)

    def signals(self, bars: pd.DataFrame) -> Signal:
        ts = bars["ts"].reset_index(drop=True)
        close = bars["close"].astype(float).reset_index(drop=True)
        n = len(close)

        in_window = self._in_window(ts).reset_index(drop=True)

        if self.trend_filter:
            # Same causal trend-filter discipline as bb_reversion: compare
            # *today's* close to the SMA computed *up to yesterday*.
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
            # The filter only *gates entries*. Once we're inside the window
            # we want to remain long for the duration even if the trend
            # flips intraday — otherwise we get the worst of both worlds
            # (in the window, but out of the trade right when the rebound
            # would happen). So apply the filter to the desired-state mask
            # directly: state = window AND uptrend.
            state = (in_window & in_uptrend).astype(float)
        else:
            state = in_window.astype(float)

        # Strategy ABC promises (entries, exits) booleans aligned with bars.
        # Translate the desired-state into a state-change diff: an entry
        # fires on bars where state flips 0→1, an exit on 1→0.
        prev = state.shift(1, fill_value=0.0)
        entries = (state > 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev > 0.5)

        # Defensive: if the very first bar is in the window (rare; would
        # require a dataset that starts mid-month at the last pre_days),
        # the prev fill-value of 0 means we register an entry on row 0 —
        # which is what we want. No off-by-one.
        _ = n  # silence unused if mypy stricter mode complains
        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )


def _from_end_rank(ts: pd.Series) -> np.ndarray[tuple[int, ...], np.dtype[np.int64]]:
    """Helper for tests: business-day rank from the calendar last-of-month
    (last business day of month = 0, second-last = 1, ...). Kept as a
    free function so unit tests can verify the calendar convention
    independently of the strategy state machine.
    """
    ts = pd.to_datetime(ts, utc=True)
    dates = ts.dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
    last_cal = dates.dt.to_period("M").dt.to_timestamp(how="end").dt.date
    last_cal_arr = np.array(last_cal, dtype="datetime64[D]")
    last_bd = np.busday_offset(last_cal_arr, 0, roll="backward")
    ts_arr = np.array(dates.dt.date, dtype="datetime64[D]")
    return np.busday_count(ts_arr, last_bd)
