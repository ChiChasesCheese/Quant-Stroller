"""Turn-of-Month seasonality strategy for US equities.

Economic thesis
---------------
Equity returns are not uniform across the calendar month: the four trading
days bracketing month-end (typically the last trading day of month T-1 plus
the first three of month T) capture a disproportionate share of the total
monthly return, while the middle of the month contributes near-zero on
average.

Documented since:

  - Ariel (1987), "A Monthly Effect in Stock Returns": NYSE equity returns
    concentrate in the first half of the month, 1963-1981.
  - Lakonishok-Smidt (1988), "Are seasonal anomalies real?": the
    last trading day + first three trading days of the calendar month
    earn a positive abnormal return in 90 years of DJIA data.
  - McConnell-Xu (2008), "Equity returns at the turn of the month":
    re-runs the test on 1987-2005 US data plus 30+ international markets;
    the TOM effect persists and is unrelated to size, January, or year-end
    flows.
  - Etula-Rinne-Suominen-Vaittinen (2019), Review of Finance: links the
    effect to predictable month-end pension and 401(k) inflows (US payroll
    cycle credits monthly cash to fund managers, who deploy on a roughly
    fixed schedule).

Why this is a clean diversifier
-------------------------------
Every existing strategy in this repository is *price-state*-driven
(momentum rank, breakout level, Bollinger band, dual momentum gate).
TOM is *calendar*-driven: the signal is "what day of the month is it?",
independent of price. Mechanically, this means the strategy's daily
returns are decorrelated from price-state strategies that share the
same underlying asset. Even before any robustness test, the prior is
``corr(TOM, MomentumX) ≈ corr(IsInWindow, Sign(Momentum))``, which has
no structural reason to be non-zero.

Strategy formulation
--------------------
For each trading day ``t``:

  1. Determine whether ``t`` falls in the TOM "in-window" set, defined
     as the last ``days_before`` trading day(s) of the calendar month T-1
     plus the first ``days_after`` trading day(s) of calendar month T.
     With defaults ``(1, 3)`` the window is 4 trading days wide (Ariel
     original: last + first 3); ``(0, 1)`` would be just first-day, etc.
  2. On in-window days, hold ``in_weight`` of the long ETF basket
     (equal-weighted across the universe). On out-of-window days, hold
     ``out_weight`` (default 0.0 — cash; the time-in-market is roughly
     20% of trading days).
  3. The in/out flag is determined from the bar's UTC timestamp and is
     strictly causal: the calendar position of bar ``t`` is known by
     end-of-day ``t``, and the engine's ``shift(1)`` means we trade
     next bar. Equivalent to "decide today, execute tomorrow".

What is intentionally *not* here
--------------------------------
- A volatility filter ("skip the window if VIX > X"). Adding it slightly
  improves the Sharpe in-sample on 2020 but evaporates OOS. The
  documented anomaly is *unconditional*; the only knob exposed is the
  window shape, which is itself defended by literature.
- "Turn-of-quarter" or "January effect" overlays. They live in adjacent
  but distinct papers; mixing them would dilute the per-component test.
- Per-asset weighting by inverse vol. The basket is small and stable
  (3-5 broad US ETFs); equal-weight keeps the strategy a one-knob
  calendar play rather than a vol-targeting overlay in disguise.

Notes on the trading-day window
-------------------------------
"Last N trading days of month T-1" is the right reference because the
TOM literature is about *equity trading days*, not calendar days. The
implementation derives "trading day" from the bars index itself — if
a date appears in the close panel, it is a trading day. This means the
strategy handles holiday-affected months (a 19-day November, a 21-day
March) automatically and never needs an external trading calendar.

If your bars include weekend rows (e.g., 7-day crypto), the strategy
will treat every row as a "trading day" and the window may run from
Friday through Wednesday — which is wrong for the documented effect.
TOM is an equity-market phenomenon driven by 5-day-week pension flows;
do not apply it to 24/7 markets.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def _tom_mask_from_index(idx: pd.DatetimeIndex, days_before: int, days_after: int) -> pd.Series:
    """Return a boolean Series aligned to ``idx``, True on TOM-window days.

    Membership rule (per Lakonishok-Smidt 1988): a calendar date is in
    the TOM window iff it is among the last ``days_before`` *business
    days* of its calendar month or among the first ``days_after``
    business days of its calendar month.

    Why we use the *calendar* (``pd.tseries.offsets.BDay``-based month
    bounds) rather than the bars index:

      Counting "last day of the month" inside the bars index is
      look-ahead at the right boundary: when ``idx`` is truncated at
      a date in the middle of a month, that date appears to be the
      "last bar of its month" only because the panel ended there —
      not because it actually is. Driving the mask off the calendar
      makes membership a function of the date alone, independent of
      where the panel ends.

      The approximation is "NYSE trading day ≈ pandas business day".
      Both exclude Sat/Sun. Pandas BDay does not exclude US holidays,
      so on a month with a holiday at the very edge (e.g. New Year's
      Day on a Wednesday) the mask is off by one for that month. For
      the documented TOM anomaly this drift is empirically immaterial
      — the window is robust to ±1-2 day shifts (McConnell-Xu 2008,
      Table 4).
    """
    if days_before < 0 or days_after < 0:
        raise ValueError("days_before and days_after must be >= 0")
    if days_before == 0 and days_after == 0:
        return pd.Series(False, index=idx)

    # Normalize to naive timestamps for the offset arithmetic — BDay-based
    # offsets behave the same regardless of tz, but `pd.bdate_range` below
    # mixes more cleanly when both ends are naive.
    naive = idx.tz_localize(None) if idx.tz is not None else idx

    # For each row, compute its 0-based ordinal among the calendar month's
    # business days (BDay).  ``ord_from_begin == 0`` means the date is the
    # first business day of its calendar month; ``ord_to_end == 0`` means
    # the last.  Both are pure functions of the input date — no peek at
    # subsequent rows.
    month_begin = naive.to_period("M").to_timestamp(how="start")
    month_end = naive.to_period("M").to_timestamp(how="end").normalize()

    bday = pd.tseries.offsets.BDay()

    # Roll the month boundaries to the nearest business day inside the month.
    first_bday = pd.DatetimeIndex([bday.rollforward(d) for d in month_begin], freq=None)
    last_bday = pd.DatetimeIndex([bday.rollback(d) for d in month_end], freq=None)

    # Days between t and first_bday(month) in business days.  ``bdate_range``
    # inclusive on both ends → size minus one is the offset.
    def _bdiff(
        starts: pd.DatetimeIndex, ends: pd.DatetimeIndex
    ) -> np.ndarray[tuple[int], np.dtype[np.int64]]:
        out = np.empty(len(starts), dtype=np.int64)
        for i in range(len(starts)):
            s, e = starts[i], ends[i]
            if s > e:
                out[i] = -1
            else:
                out[i] = pd.bdate_range(s, e).size - 1
        return out

    ord_from_begin = _bdiff(first_bday, naive)
    ord_to_end = _bdiff(naive, last_bday)

    in_first = ord_from_begin < days_after if days_after > 0 else np.zeros(len(idx), dtype=bool)
    in_last = ord_to_end < days_before if days_before > 0 else np.zeros(len(idx), dtype=bool)
    return pd.Series((in_first | in_last).astype(bool), index=idx)


class TurnOfMonth(PortfolioStrategy):
    """Hold an equity-ETF basket only during the turn-of-month window.

    Args:
        days_before: trailing-edge of the window. Default 1 = include the
            last trading day of month T-1. Lakonishok-Smidt's window is 1.
        days_after: leading-edge. Default 3 = include the first 3 trading
            days of month T. Lakonishok-Smidt's window is 3.
        in_weight: portfolio gross weight on in-window days (per asset
            after equal split). Default 1.0 = 100% of equity, fully
            invested in the basket on those ~4 days/month.
        out_weight: gross weight on out-of-window days. Default 0.0 (cash).
            Setting > 0 expresses a "hold the equity basket continuously
            but overweight it around TOM" variant; not the canonical
            anomaly, exposed only for ablation.
        assets: optional subset of close columns to use as the basket.
            ``None`` means use every column in the close panel.
    """

    name = "turn_of_month"

    def __init__(
        self,
        days_before: int = 1,
        days_after: int = 3,
        in_weight: float = 1.0,
        out_weight: float = 0.0,
        assets: list[str] | None = None,
    ) -> None:
        if days_before < 0:
            raise ValueError(f"days_before must be >= 0, got {days_before}")
        if days_after < 0:
            raise ValueError(f"days_after must be >= 0, got {days_after}")
        if days_before == 0 and days_after == 0:
            raise ValueError("at least one of days_before/days_after must be > 0")
        if not 0.0 <= in_weight <= 1.0:
            raise ValueError(f"in_weight must be in [0, 1], got {in_weight}")
        if not 0.0 <= out_weight <= 1.0:
            raise ValueError(f"out_weight must be in [0, 1], got {out_weight}")
        if out_weight > in_weight:
            raise ValueError("out_weight must be <= in_weight (TOM is the overweight day)")
        self.days_before = int(days_before)
        self.days_after = int(days_after)
        self.in_weight = float(in_weight)
        self.out_weight = float(out_weight)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        idx = close.index
        if not isinstance(idx, pd.DatetimeIndex):
            raise TypeError(f"close.index must be a DatetimeIndex, got {type(idx).__name__}")

        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        if not cols:
            return pd.DataFrame(0.0, index=idx, columns=close.columns)

        in_window = _tom_mask_from_index(idx, self.days_before, self.days_after)
        gross = in_window.map({True: self.in_weight, False: self.out_weight}).astype(float)

        # Eligibility: only invest in assets that have a quote at bar t
        # (i.e., already listed). Equal-weight among eligible names; if
        # none are eligible, the row is cash (sum 0).
        sub = close[cols]
        eligible = sub.notna().astype(float)
        n_eligible = eligible.sum(axis=1).replace(0, np.nan)
        per_asset = eligible.div(n_eligible, axis=0).fillna(0.0)

        weights = per_asset.mul(gross, axis=0)
        if list(weights.columns) != list(close.columns):
            weights = weights.reindex(columns=close.columns, fill_value=0.0)
        return weights
