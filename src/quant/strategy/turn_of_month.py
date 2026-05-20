"""Turn-of-Month (TOM) calendar-anomaly strategy.

Economic thesis
---------------
Across the post-war US equity record, *essentially all* of the equity
premium accrues on a narrow window of trading days around month-end.
Holding the index only during that window and sitting in cash otherwise
matches or beats buy-and-hold on Sharpe at a fraction of the volatility.

Three canonical references:

  - Ariel (1987), "A Monthly Effect in Stock Returns", *Journal of
    Financial Economics*, finds that mean returns are positive in the
    first half of trading months and zero in the second half on the
    1963-1981 CRSP value-weighted index.
  - Lakonishok & Smidt (1988), "Are Seasonal Anomalies Real? A Ninety-Year
    Perspective", *Review of Financial Studies*, document the
    last-day-of-month + first-three-days-of-next-month effect on the
    Dow back to 1897.
  - McConnell & Xu (2008), "Equity Returns at the Turn of the Month",
    *Financial Analysts Journal*, confirm the effect persists through
    1987-2005 in the US and find it in 31 of 35 international markets.

The likeliest mechanism is the calendar of institutional flows:
month-end portfolio rebalancing, pension/401(k) contributions
clearing in the first few business days of the next month, and
mutual-fund window-dressing. None of these flows exist in crypto
(24/7 markets with no fiscal-month structure), so a *negative result*
on BTC/ETH is the predicted outcome and strengthens the economic
story rather than weakening it.

Why this is a complement, not a substitute, to existing strategies
------------------------------------------------------------------
The repository's twelve existing strategies are all *price-pattern* or
*momentum* driven: SMA/Donchian crossovers, cross-sectional ranking on
past returns, risk parity by realized vol, Bollinger reversion. None
are *calendar-driven*. TOM trades exactly the four days a month where
the price-pattern strategies tend to be in equity-curve trough territory
(month-end vol spikes / first-week reversals). Mechanically that gives
it almost-orthogonal exposure to the existing line-up.

Holding cash ~80% of the trading time also caps tail-risk: the strategy
literally cannot be in a long position during the bulk of large
drawdown windows (e.g. mid-October 2008, mid-March 2020, mid-2022),
because those drops did not happen on turn-of-month bars.

Signal construction
-------------------
A bar t is **in-window** if either:

  - ``day_in_month(t) <= post_days`` — the first ``post_days`` trading
    days of the month, inclusive of t.
  - ``days_to_month_end(t) <= pre_days`` — t is within ``pre_days`` of
    the *last* trading day of the month, inclusive.

These two windows merge at the actual month boundary. With defaults
(pre=1, post=3) the strategy holds equities on the last trading day of
month M plus the first three trading days of month M+1 — a four-day
window aligned with the McConnell-Xu specification.

Optional trend filter: gate entries on ``close > SMA(trend_window)``,
Connors-style. Off by default — McConnell-Xu show the TOM premium
holds in both bull and bear regimes; the filter is exposed only for
ablation and for users who want a strict tail-risk safeguard.

A subtle causality point
------------------------
``day_in_month(t)`` is strictly causal: it counts past bars within the
month. ``days_to_month_end(t)`` is **calendar-causal but data-future**:
to know if today is the last trading day of the month, the strategy
inspects whether bars after t are still in the same calendar month.

In production this is *not* a look-ahead leak: the NYSE / NASDAQ
trading-day calendar is published a year in advance. The risk it
introduces is purely test-bench — truncating the dataset mid-month
can flip the answer for the trailing days of the partial month.

The associated unit test pins this down by truncating only on a
month boundary. Documented in the test and in the research note.

What is intentionally not here
------------------------------
- Shorting the *middle* of the month. Ariel's 1987 result is one-sided
  — middle-of-month returns are statistically zero, not negative.
  Shorting flat-mean periods would just add transaction costs.
- Position sizing. Single-asset ``Strategy`` is binary long/flat.
  Wrap with the portfolio-level vol target if needed.
- "January effect" overlay. That is a separate seasonal anomaly
  (different mechanism, different month).
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the turn-of-month window; cash otherwise."""

    def __init__(
        self,
        pre_days: int = 1,
        post_days: int = 3,
        trend_window: int = 200,
        use_trend_filter: bool = False,
    ) -> None:
        """
        Args:
            pre_days: number of trading days at month-end included in the
                long window. ``1`` means the last trading day of the month
                only (McConnell-Xu specification). ``0`` disables the
                pre-window entirely.
            post_days: number of trading days at month-start included in
                the long window. ``3`` is the McConnell-Xu specification.
                ``0`` disables the post-window entirely.
            trend_window: SMA window for the optional trend filter.
                Conventional value is 200 (Connors-style).
            use_trend_filter: gate entries on ``close > SMA(trend_window)``.
                Off by default. The TOM effect is statistically robust in
                bear markets (McConnell-Xu Table 4), so the filter is not
                required — it's exposed for users who want an extra
                tail-risk safeguard at the cost of foregone entries.
        """
        if pre_days < 0:
            raise ValueError(f"pre_days must be >= 0, got {pre_days}")
        if post_days < 0:
            raise ValueError(f"post_days must be >= 0, got {post_days}")
        if pre_days == 0 and post_days == 0:
            raise ValueError("at least one of pre_days, post_days must be > 0")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.pre_days = int(pre_days)
        self.post_days = int(post_days)
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = f"tom_pre{pre_days}_post{post_days}" + (
            f"_trend{trend_window}" if use_trend_filter else ""
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        ts = pd.to_datetime(bars["ts"], utc=True)
        # Calendar month as period. Each row inherits its bar's month.
        # ``to_period`` is a calendar operation; UTC offset is dropped on
        # purpose (months are timezone-agnostic for our purposes).
        periods = ts.dt.tz_convert(None).dt.to_period("M")

        # day_in_month: 1-indexed count of bars in the same month up to and
        # including t. Strictly causal — uses only past bars in this month.
        day_in_month = periods.groupby(periods).cumcount() + 1

        # month_size: total bars per month. Uses future bars within the
        # same month (calendar-future, see module docstring).
        month_size = periods.groupby(periods).transform("count")
        days_to_end = month_size - day_in_month + 1  # 1 == last trading day

        in_post = (
            day_in_month <= self.post_days
            if self.post_days > 0
            else pd.Series(False, index=bars.index)
        )
        in_pre = (
            days_to_end <= self.pre_days
            if self.pre_days > 0
            else pd.Series(False, index=bars.index)
        )
        in_window = (in_pre | in_post).reset_index(drop=True).astype(bool)

        # Optional trend filter (strictly causal).
        if self.use_trend_filter:
            close = bars["close"].astype(float).reset_index(drop=True)
            trend = close.rolling(self.trend_window, min_periods=self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
            in_window = in_window & in_uptrend

        # Translate the in-window boolean into entry / exit events.
        prev = in_window.shift(1, fill_value=False).astype(bool)
        entries = (in_window & ~prev).astype(bool)
        exits = (~in_window & prev).astype(bool)

        return Signal(
            long_entries=entries.reset_index(drop=True),
            long_exits=exits.reset_index(drop=True),
        )
