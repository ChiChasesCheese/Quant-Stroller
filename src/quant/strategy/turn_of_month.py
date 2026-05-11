"""Turn-of-Month (TOM) seasonality strategy.

Economic thesis
---------------
A persistent anomaly first formalized by Ariel (1987) and Lakonishok-Smidt
(1988): risky-asset returns are abnormally high in a tight calendar window
spanning the last 1-2 trading days of a month and the first 3-4 trading days
of the next month. McConnell-Xu (2008) re-tested it on 31 international
indices and 23 large-cap US names; the effect was significant in 30 markets
and survived sub-period and transaction-cost robustness checks. It has been
attributed to month-end cash inflows into mutual funds, payroll-driven
401(k) automatic purchases, and end-of-month window dressing.

Why this is defensible against overfitting:
  - The window is **calendar-defined**, not learned from data.
  - The (1, 3) default — long the last trading day + first 3 trading days of
    next month — is the modal choice in the literature; we did not search it.
  - There is no rolling lookback, no z-score, no threshold. The signal is a
    deterministic function of the calendar.
  - The exposure is bounded: ~4 of every ~21 trading days, so the strategy
    is in cash ~80% of the time. Survivorship-bias-on-a-rocketship is
    structurally impossible to exploit.

Causality
---------
``signals`` is computed purely from the timestamp index — there is no
peek into close/volume. Entries/exits are bar-aligned booleans; the engine
shifts execution by one bar (fill at next close).

Implementation notes
--------------------
``last_days`` and ``first_days`` are the only two parameters and both have
30-year-old literature anchors:
  - Ariel 1987: long ``last_days=1`` through ``first_days=8``
  - Lakonishok-Smidt 1988: -1 through +3  (so ``last_days=1, first_days=3``)
  - McConnell-Xu 2008 (modern preferred): -1 through +3
  - Cooper-McConnell-Ovtchinnikov 2006: -3 through +3 (looser definition)
We default to (1, 3) — the McConnell-Xu choice — and report robustness
across the neighbourhood (0..2, 2..5) in the research note.

The strategy is long-only. Signals are emitted as booleans aligned with the
input ``bars.index`` so they slot into ``Signal.long_entries`` /
``Signal.long_exits`` without modification.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the last ``last_days`` + first ``first_days`` trading days of each month.

    Parameters
    ----------
    last_days
        Number of last trading days of the *current* month to be long.
        ``1`` means: only the final trading day (``-1`` in the literature).
        ``0`` means: skip the month-end side entirely.
    first_days
        Number of first trading days of the *next* month to be long.
        ``3`` means: the first three trading days (``+1, +2, +3``).
        Must be ``>= 1`` since exiting at month boundary would otherwise
        give a one-bar window.
    """

    def __init__(self, last_days: int = 1, first_days: int = 3) -> None:
        if last_days < 0:
            raise ValueError(f"last_days must be >= 0, got {last_days}")
        if first_days < 1:
            raise ValueError(f"first_days must be >= 1, got {first_days}")
        self.last_days = last_days
        self.first_days = first_days
        self.name = f"tom_{last_days}_{first_days}"

    def _in_window(self, ts: pd.DatetimeIndex) -> pd.Series:
        """Boolean Series: True on bars inside the TOM window.

        Pure function of the timestamp index — no price data touched.
        Uses a calendar Mon-Fri business-day rank so the result on any
        bar is independent of how the input series is truncated.
        Holidays are not modelled, so on a market with a holiday at
        month boundary the window may shift by one trading day; the
        anomaly window is wide enough to absorb this without bias.
        """
        # Strip tz and normalise to date for numpy business-day math.
        dates = ts.tz_convert(None) if ts.tz is not None else ts
        dates_np = dates.normalize().to_numpy(dtype="datetime64[D]")

        # Calendar month bounds (first day of month, first day of next month).
        month_start = dates_np.astype("datetime64[M]").astype("datetime64[D]")
        next_month_start = (dates_np.astype("datetime64[M]") + np.timedelta64(1, "M")).astype(
            "datetime64[D]"
        )

        # Number of business days from month_start (inclusive) to today,
        # treating today as a business day. Result is 1 for the first
        # business day of the month, etc.
        bday_from_start = np.busday_count(month_start, dates_np) + np.is_busday(dates_np).astype(
            np.int64
        )
        # Business days remaining in the month from today (inclusive).
        # 1 means today is the last business day of the month.
        bday_to_end = np.busday_count(dates_np, next_month_start)

        is_first_n = bday_from_start <= self.first_days
        if self.last_days == 0:
            in_window = is_first_n
        else:
            is_last_n = (bday_to_end >= 1) & (bday_to_end <= self.last_days)
            in_window = is_first_n | is_last_n
        return pd.Series(in_window.astype(bool), index=range(len(ts)))

    def signals(self, bars: pd.DataFrame) -> Signal:
        if len(bars) == 0:
            empty = pd.Series([], dtype=bool, index=bars.index)
            return Signal(long_entries=empty, long_exits=empty)

        ts = pd.DatetimeIndex(bars["ts"])
        in_window = self._in_window(ts).to_numpy()

        flag = pd.Series(in_window, index=bars.index)
        prev = flag.shift(1, fill_value=False)
        entries = flag & ~prev
        exits = ~flag & prev
        return Signal(
            long_entries=entries.fillna(False).astype(bool),
            long_exits=exits.fillna(False).astype(bool),
        )
