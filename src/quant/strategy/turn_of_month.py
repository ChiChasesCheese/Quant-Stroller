"""Turn-of-month (TOM) seasonal strategy: long around month-end / month-start.

Economic thesis
---------------
A well-documented calendar anomaly: cumulative equity returns over the
last few trading days of one month and the first few trading days of the
next account for a disproportionate share of the year's total return,
while the "middle of the month" averages near zero. The classical
references:

  - Ariel, R. A. (1987), "A monthly effect in stock returns",
    *Journal of Financial Economics* 18(1): 161-174. Documented that
    almost all of NYSE's gains 1963-1981 occurred in the first half
    of the calendar month, with the largest single-day contributions
    on the last trading day of the prior month and the first three
    of the new month.
  - Lakonishok, J. & Smidt, S. (1988), "Are seasonal anomalies real?
    A ninety-year perspective", *Review of Financial Studies* 1(4):
    403-425. Confirmed Ariel on 90 years of DJIA (1897-1986); the
    last trading day of a month plus the first three of the next
    deliver about half of all market returns.
  - McConnell, J. J. & Xu, W. (2008), "Equity returns at the turn of
    the month", *Financial Analysts Journal* 64(2): 49-64. Updated
    through 2005 across 35 country markets; TOM effect still positive
    and statistically significant out of sample post-publication.
  - Etula, E., Rinne, K., Suominen, M. & Vaittinen, L. (2020),
    "Dash for cash: monthly market impact of institutional liquidity
    needs", *Review of Financial Studies* 33(1): 75-111.
    Mechanism: month-end portfolio rebalancing flows by pension funds
    and mutual funds drive predictable buying pressure at TOM.

The economic mechanisms (all causal, all still operating in 2025):

  1. **Payroll-driven 401(k) / IRA contributions**: many US employers
     pay on the 1st and 15th; auto-investment programs deploy the cash
     into equity index funds within 1-3 business days. This concentrates
     systematic buy flow at the start of each month.
  2. **Month-end portfolio rebalancing**: managed accounts and target-
     date funds rebalance to target weights at month-end. After equity
     drawdowns this triggers buying.
  3. **Performance attribution boundaries**: institutional NAVs are
     struck at month-end. Managers protect month-end snapshots by
     supporting positions into the close on the last trading day.
  4. **Equity index quarterly rebalancing days clustering** (Russell,
     S&P) often fall near month-end, generating predictable index
     fund flow.

Why this complements the repo's existing trend / reversion strategies
-------------------------------------------------------------------
Every existing strategy in ``src/quant/strategy/`` keys off **price**:
Donchian breakouts (``trend_following``, ``sma_crossover``), Bollinger
band breaches (``bb_reversion``), cross-sectional or absolute momentum
(``cs_momentum``, ``dual_momentum``, ``risk_parity`` weighted by
volatility). Turn-of-month keys off **the calendar** — the entry decision
is independent of price. Mechanically this gives near-zero correlation
to the existing book on a daily-return basis, and that orthogonality is
the diversification value-add even if the stand-alone Sharpe is modest.

Signal construction
-------------------
For each bar at timestamp ``t``:

  - ``business_days_to_month_end(t)`` = N where N is the count of
    weekdays (Mon-Fri) from ``t`` through the last calendar day of the
    same month, inclusive. So N = 1 if ``t`` is the last weekday of
    the month, N = 2 if there is exactly one more weekday after ``t``
    in the same month, and so on.
  - ``business_days_from_month_start(t)`` = M where M is the count of
    weekdays from the first calendar day of the same month through
    ``t``, inclusive. So M = 1 if ``t`` is the first weekday of the
    month.
  - The signal is "long" (state = 1) when
        ``N <= pre_days``  OR  ``M <= post_days``
    and "flat" (state = 0) otherwise.

Crucially, both quantities are computed from ``t`` **alone**, by mapping
to its calendar position; no other bar in the panel is referenced. This
is strictly causal: the trading calendar is published a year ahead, so
"two trading days from month-end" is information available the day before.

The default calendar is the Mon-Fri weekday calendar
(``np.busday_count``). US market holidays (~9 / year) are not embedded;
on a holiday-adjacent bar the signal may persist one extra day. The
strategy class exposes ``holidays`` so a strict NYSE calendar can be
plugged in if available.

Optional trend filter
---------------------
The naive TOM strategy still buys into 2008-style cascading-bear regimes
(McConnell-Xu show TOM is positive over 1987-2005 but in some sub-periods
it's flat). To control left-tail risk, ``use_trend_filter=True`` gates
entries on ``close > SMA(trend_window)``. With ``trend_window=200``
this matches the same risk-off discipline used in ``bb_reversion`` and
``trend_following``.

Why the trend filter defaults to OFF
------------------------------------
Adding a trend filter to a seasonal anomaly introduces in-sample tuning
risk: the filter's threshold and lookback could be tuned to back-fit
known crisis dates. The literature defaults (Lakonishok-Smidt 1988,
McConnell-Xu 2008) do NOT include a trend filter, so to preserve a clean
priors-only-no-tuning baseline, the default is OFF. We expose the
filter for ablation testing and run both variants in the validation
harness — see ``research/turn_of_month.md`` §5.

State and execution
-------------------
TOM is a stateless calendar gate: ``state[t] = 1 iff is_tom_day(t)``
(possibly AND gated by the trend filter). Long/flat boolean events are
derived by edge-detection on ``state`` so that the engine's signal
contract (entries=state up, exits=state down) is satisfied.

What is intentionally *not* here
--------------------------------
- Position sizing by realized volatility: the engine is binary
  long/flat. For vol-target sizing wrap with the portfolio layer.
- Short side. The TOM premium is positive (returns higher around month-
  end / month-start than mid-month), but selling the mid-month with a
  long-flat single-asset Strategy is not possible without engine
  changes (engines are long-only). A short-mid-month variant would
  symmetrically capture the *deviation*, doubling gross exposure for
  a likely sub-marginal Sharpe contribution.
- Day-of-month tuning. ``pre_days`` and ``post_days`` are exposed
  but the defaults (3, 3) are at the centre of the 1-5 range that
  every published TOM study reports as positive; we do not tune.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long around month-end and month-start; flat in the middle of the month."""

    def __init__(
        self,
        pre_days: int = 3,
        post_days: int = 3,
        use_trend_filter: bool = False,
        trend_window: int = 200,
        holidays: list[str] | None = None,
    ) -> None:
        """
        Args:
            pre_days: enter long during the last ``pre_days`` weekdays of
                each calendar month, inclusive of the last weekday. ``1``
                means "just the last weekday".
            post_days: stay long during the first ``post_days`` weekdays
                of each calendar month, inclusive of the first weekday.
            use_trend_filter: when True, gate entries on ``close > SMA200``.
                See module docstring for why default is OFF.
            trend_window: SMA window for the trend filter. Ignored when
                ``use_trend_filter`` is False. Default 200 matches the
                same convention used in ``bb_reversion``.
            holidays: optional list of ISO date strings (``YYYY-MM-DD``)
                to treat as non-trading days in addition to weekends.
                When None, the bare Mon-Fri weekday calendar is used.
                The strategy is robust to small calendar errors —
                misclassifying ~9 holidays / year shifts the entry by
                at most one trading day. Provided here for users with
                a published NYSE/EUREX/etc. calendar.

        Raises:
            ValueError: if any argument is out of its valid range.
        """
        if pre_days < 0:
            raise ValueError(f"pre_days must be >= 0, got {pre_days}")
        if post_days < 0:
            raise ValueError(f"post_days must be >= 0, got {post_days}")
        if pre_days == 0 and post_days == 0:
            raise ValueError("at least one of pre_days / post_days must be > 0")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.pre_days = int(pre_days)
        self.post_days = int(post_days)
        self.use_trend_filter = bool(use_trend_filter)
        self.trend_window = int(trend_window)
        self.holidays = tuple(holidays) if holidays is not None else ()
        suffix = f"_tf{trend_window}" if use_trend_filter else ""
        self.name = f"tom_{pre_days}_{post_days}{suffix}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def signals(self, bars: pd.DataFrame) -> Signal:
        ts = pd.DatetimeIndex(bars["ts"])
        n = len(ts)
        if n == 0:
            empty = pd.Series(dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        # Strip timezone for np.busday_count which works in naive datetime64[D].
        ts_naive = ts.tz_convert("UTC").tz_localize(None) if ts.tz is not None else ts
        dates = ts_naive.normalize().values.astype("datetime64[D]")

        bdays_remaining = self._busday_remaining_in_month(dates)
        bdays_elapsed = self._busday_elapsed_in_month(dates)

        is_tom = (bdays_remaining <= self.pre_days) | (bdays_elapsed <= self.post_days)
        state = pd.Series(is_tom, index=bars.index, dtype=bool)

        if self.use_trend_filter:
            close = bars["close"].astype(float).reset_index(drop=True)
            # SMA shifted by 1: today's close is NOT inside the rolling window.
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
            in_uptrend.index = bars.index
            # AND: TOM gate is necessary, trend gate is necessary.
            state = state & in_uptrend

        # Edge-detect to produce entries / exits matching the Signal contract.
        state_int = state.astype(int)
        prev = state_int.shift(1, fill_value=0)
        entries = (state_int > prev).reset_index(drop=True).astype(bool)
        exits = (state_int < prev).reset_index(drop=True).astype(bool)
        return Signal(long_entries=entries, long_exits=exits)

    # ------------------------------------------------------------------
    # Calendar helpers — strictly causal: only ``t``'s timestamp is used.
    # ------------------------------------------------------------------

    def _holidays_array(self) -> np.ndarray[tuple[int, ...], np.dtype[np.datetime64]]:
        if not self.holidays:
            return np.array([], dtype="datetime64[D]")
        return np.array(self.holidays, dtype="datetime64[D]")

    def _busday_remaining_in_month(
        self, dates: np.ndarray[tuple[int, ...], np.dtype[np.datetime64]]
    ) -> np.ndarray[tuple[int, ...], np.dtype[np.int_]]:
        """Count of business days from each date through the last day of its
        calendar month (inclusive). ``1`` means the date itself is the last
        weekday of the month.

        Strictly causal: depends only on the calendar position of each date,
        not on any other bar. The full-year exchange calendar is published
        at the start of the year, so this is known information at the time
        the signal is computed.
        """
        # Day after the end of the calendar month containing each date.
        # busday_count is exclusive of the end date, so this gives the
        # inclusive count [date, month_end].
        months = dates.astype("datetime64[M]")
        day_after_me = (months + np.timedelta64(1, "M")).astype("datetime64[D]")
        holidays = self._holidays_array()
        out = np.busday_count(dates, day_after_me, holidays=holidays)
        # If today is a holiday/weekend, busday_count would still treat it
        # as if today is a business day at the lower bound. For non-trading
        # bar timestamps this is fine since bars don't exist there.
        return out.astype(int)

    def _busday_elapsed_in_month(
        self, dates: np.ndarray[tuple[int, ...], np.dtype[np.datetime64]]
    ) -> np.ndarray[tuple[int, ...], np.dtype[np.int_]]:
        """Count of business days from the first day of the calendar month
        through each date (inclusive). ``1`` means the date itself is the
        first weekday of the month.

        Strictly causal — same justification as ``_busday_remaining_in_month``.
        """
        months = dates.astype("datetime64[M]").astype("datetime64[D]")
        # busday_count is exclusive of the end, so add one to include `dates`.
        day_after = dates + np.timedelta64(1, "D")
        holidays = self._holidays_array()
        out = np.busday_count(months, day_after, holidays=holidays)
        return out.astype(int)
