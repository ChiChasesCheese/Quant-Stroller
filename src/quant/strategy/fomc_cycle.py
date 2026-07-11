"""FOMC-cycle equity time-series strategy.

Long during **even weeks (0, 2, 4)** of the Cieslak-Morse-Vissing-Jorgensen
(2019) FOMC cycle, flat otherwise. Applied to a broad-market US ETF; the
research script combines four such per-ETF strategies (SPY / QQQ / IWM / DIA)
into an equal-weight basket for the headline.

Economic thesis
---------------
Cieslak-Morse-Vissing-Jorgensen document that the entire US equity risk
premium 1994-2016 accrued in the "even weeks" (0, 2, 4) of the FOMC cycle,
with odd weeks earning ~0. Proposed mechanism: Fed liquidity provision /
temporary discount-window openings + pre-announcement drift arbitraged
into the days *before* the news, biweekly.

Why this is different from turn-of-month / calendar seasonality
---------------------------------------------------------------
Turn-of-month is dated to *calendar month-ends* (pension rebalancing,
mutual-fund distribution flows). The FOMC cycle is dated to a *policy
calendar* (8 scheduled meetings per year + inter-meeting emergency cuts);
its mechanism (Fed operations) is unrelated to any month-boundary effect.
Empirically the two calendars align only occasionally, so the signals are
distinct.

Conventions
-----------
- No parameter to fit at strategy level: the calendar is exogenous
  (published FOMC dates) and the "even weeks" rule is a fixed contract
  from the paper. The research script does test parameter neighbours
  (varying which cycle weeks count as "even") for stability.
- Long / flat only. This is a *pure timing* signal — no cross-sectional
  ranking, no volatility scaling, no leverage. Basket combination happens
  at the research-script layer.
- Signal computed strictly from ``bars["ts"]`` (a UTC timestamp column);
  never touches OHLCV, so it's automatically robust to price data noise.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.fomc_calendar import is_even_week
from quant.strategy.base import Signal, Strategy


class FOMCCycleEquity(Strategy):
    """Long during FOMC even weeks (0, 2, 4), flat during odd/undefined.

    The default parameterisation matches the Cieslak et al. contract exactly.
    Alternative even-week sets can be supplied to test parameter neighbours
    (e.g. ``even_weeks=(0, 2)`` = only weeks 0-4 after each FOMC).
    """

    def __init__(self, even_weeks: tuple[int, ...] = (0, 2, 4)) -> None:
        if not even_weeks:
            raise ValueError("even_weeks must be non-empty")
        allowed = {-1, 0, 1, 2, 3, 4, 5}
        bad = [w for w in even_weeks if w not in allowed]
        if bad:
            raise ValueError(f"even_weeks must be a subset of {sorted(allowed)}; got {bad}")
        self.even_weeks: tuple[int, ...] = tuple(sorted(set(even_weeks)))
        suffix = "_".join(str(w) for w in self.even_weeks)
        self.name = f"fomc_cycle_w{suffix}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        ts = pd.DatetimeIndex(bars["ts"])

        if self.even_weeks == (0, 2, 4):
            pos_state = is_even_week(ts)
        else:
            from quant.alpha.fomc_calendar import cycle_week

            w = cycle_week(ts)
            pos_state = w.isin([float(x) for x in self.even_weeks])

        pos_state = pos_state.astype(bool)
        pos_state = pd.Series(pos_state.to_numpy(), index=bars.index, dtype=bool)

        prev = pos_state.shift(1, fill_value=False)
        entries = pos_state & (~prev)
        exits = (~pos_state) & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )


__all__ = ["FOMCCycleEquity"]
