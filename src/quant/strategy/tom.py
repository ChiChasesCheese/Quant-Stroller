"""Turn-of-month seasonal long-only strategy.

Economic thesis
---------------
Equity returns over the post-war US sample are not uniformly distributed across
the trading days of a calendar month — they cluster around the month boundary.
The canonical references:

  - Ariel (1987), *Journal of Finance*: the first half of the month accounts
    for essentially all of the equity premium on the CRSP value-weighted index
    1963-1981.
  - Lakonishok & Smidt (1988), *Review of Financial Studies*: average daily
    Dow return on the last trading day of month + first three trading days
    of next month is roughly four to five times the unconditional daily mean,
    over the period 1897-1986.
  - McConnell & Xu (2008), *Financial Analysts Journal*: the effect persists
    on SPX and EAFE through 2005 with negligible decay; also documented on
    non-US developed markets, suggesting the driver is not US-specific
    market microstructure.
  - Etula, Rinne, Suominen, Vaittinen (2020): the effect is consistent with
    a structural liquidity / cash-flow story (month-end payroll, pension
    contribution, fund rebalancing flows hit equity demand right around the
    calendar boundary) rather than behavioural overreaction.

Why this complements the existing repo
--------------------------------------
The 12 strategies on ``main`` are either trend-following (SMA crossover,
Donchian, dual momentum, cross-sectional momentum, risk parity variants) or
single-asset price-band mean reversion (BBReversion, grid). All are
*reactive* to price — they read price history and decide. ToM is
*orthogonal*: it reads only the wall-clock calendar. Its returns therefore
flow on a different cadence and the daily-return correlation with any of
the above is mechanically near zero, irrespective of the asset.

Design
------
A long-only single-asset strategy (``Strategy`` ABC, like BBReversion). At
each bar we ask two questions, both strictly causal:

  1. Is today's calendar day within the turn-of-month window? Concretely:
     ``day(ts_t) <= post_days`` OR ``day(ts_t) > days_in_month(ts_t) - pre_days``.
     This is a property of ``ts_t`` alone, no price input.

  2. Optional trend filter: is ``close_t > SMA_trend(close)_{t-1}``?
     This is the same Connors-style 200-day filter used in BBReversion.
     Without it, ToM would also fire entries during severe bear regimes
     (Sep-Oct 2008, Mar 2020, 2022) where the boundary-flow effect tends
     to be swamped by deleveraging selling. The filter trades a small
     fraction of the long-window for a much smaller tail-loss.

The Donchian state-machine pattern from ``trend_following`` /
``bb_reversion`` then converts (in_window, in_uptrend) to entry / exit
events the engine consumes. Causality discipline: the trend SMA is
``shift(1)``-ed so today's close is not in the window it is being
compared to.

Calendar-day vs trading-day choice
----------------------------------
The literature defines the window in *trading days* (e.g. "last 1 + first
3 trading days"). We use *calendar days* instead, for two reasons:

  - Calendar position is known at the end of bar t from ``ts_t`` alone.
    Trading-day position requires knowing whether bar ``t+1`` exists in
    the same calendar month, which we cannot know until we observe
    ``ts_{t+1}``. A trading-day implementation either accepts a one-bar
    look-ahead or is rejected here on causality grounds.

  - The mapping between calendar days and trading days for daily bars is
    roughly 5/7. The literature default of "last 1 + first 3 trading
    days" corresponds approximately to calendar ``pre_days=2,
    post_days=4``. We default to ``pre_days=3, post_days=3`` which gives
    six calendar days per month and 4-5 trading days on a US-equity
    calendar — close to Lakonishok-Smidt's classic "last 1 + first 4
    trading days" window.

Sizing & execution
------------------
Binary long/flat — the ``Strategy`` ABC's contract. The engine performs
``state[t] → weight[t+1]`` causal shifting, so an entry signalled at the
close of bar ``t-1`` is filled at the close of bar ``t`` and earns the
``t → t+1`` return. The window's return-earning days therefore differ
from the literal "long during ToM days" definition by one bar, which is
the standard execution lag and is reflected in the validation harness.

What is intentionally *not* here
--------------------------------
- A volatility target. The single-asset ``Strategy`` ABC is binary; a
  vol-targeted ToM wrapper belongs at the portfolio level via
  ``apply_vol_target`` from ``regime.py``.
- A cross-asset rebalance. ToM is asset-agnostic by construction; you
  apply it independently to each instrument and the equity curves
  diversify because the cash-pool is unused between ToM windows. The
  portfolio composition is a separate concern from the signal.
- Shorting the middle of the month. A symmetric short during the mid-
  month "drift" is documented (Lakonishok-Smidt), but the magnitude is
  far smaller than the long ToM, and adding short exposure conflicts
  with the long-only conventions of the rest of the repo.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long the asset on the last ``pre_days`` and first ``post_days`` calendar
    days of each month, conditional on a Connors-style long-term trend filter."""

    def __init__(
        self,
        pre_days: int = 3,
        post_days: int = 3,
        trend_window: int = 200,
        use_trend_filter: bool = True,
    ) -> None:
        """
        Args:
            pre_days: how many calendar days at the end of each month belong
                to the long window. ``pre_days=3`` means days
                ``{days_in_month-2, days_in_month-1, days_in_month}`` are
                included. Set to ``0`` to drop the pre-month leg.
            post_days: how many calendar days at the start of each month
                belong to the long window. ``post_days=3`` means days
                ``{1, 2, 3}`` are included. Set to ``0`` to drop the
                post-month leg.
            trend_window: rolling SMA window for the regime filter. Larger
                = more conservative, fewer windows entered during downtrends.
                ``use_trend_filter=False`` disables entirely.
            use_trend_filter: gate entries on ``close > SMA(trend_window)``.
                When False the strategy is the naive Lakonishok-Smidt rule —
                included for ablation, never as a running configuration on
                real money.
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
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"tom_pre{pre_days}_post{post_days}_t{trend_window}"
            if use_trend_filter
            else f"tom_pre{pre_days}_post{post_days}_NOFILTER"
        )

    def _in_window(self, ts: pd.Series) -> pd.Series:
        """Boolean Series — True iff ``ts[t]`` is in the ToM calendar window.

        Computed from the timestamp alone — no price input, no look-ahead.
        ``ts`` must be a tz-aware datetime Series.
        """
        day = ts.dt.day
        days_in_month = ts.dt.days_in_month
        pre_window = day > (days_in_month - self.pre_days) if self.pre_days > 0 else False
        post_window = day <= self.post_days if self.post_days > 0 else False
        if isinstance(pre_window, bool) and isinstance(post_window, bool):
            # Both legs disabled — caller is guarded against this in __init__.
            return pd.Series(False, index=ts.index)
        result = pre_window | post_window
        return pd.Series(result, index=ts.index).astype(bool)

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        ts = bars["ts"].reset_index(drop=True)
        n = len(close)

        in_window = self._in_window(ts)

        if self.use_trend_filter:
            # Same shift discipline as bb_reversion / trend_following: today's
            # close must not be inside its own rolling window.
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
        else:
            in_uptrend = pd.Series(True, index=close.index)

        target_state = in_window & in_uptrend
        # Edge case: leading bars where trend isn't defined yet — fillna handles
        # the NaN comparison, so target_state is False there. No entries fire.

        # Convert desired-state to entry / exit events. Donchian-style:
        #   entry[t] = state[t] & ~state[t-1]
        #   exit[t]  = ~state[t] & state[t-1]
        # The vbt engine then carries the state via its state machine. With a
        # daily seasonal strategy the entries / exits fire ~once per month —
        # cheap.
        state = target_state.astype(bool).reset_index(drop=True)
        prev = state.shift(1, fill_value=False).astype(bool)
        entries = state & ~prev
        exits = ~state & prev

        # Guarantee no trailing data leaks past n. Defensive — pandas should
        # preserve length but we assert the contract anyway.
        assert len(entries) == n
        assert len(exits) == n

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )


def _trading_day_index_within_month(
    ts: pd.Series,
) -> np.ndarray[tuple[int, ...], np.dtype[np.int64]]:
    """Helper for downstream research scripts: 0-indexed trading-day number
    within month. Exposed for the validation harness; not used in the signal
    computation itself (which uses calendar days only)."""
    month_key = pd.PeriodIndex(ts.dt.tz_convert("UTC").dt.tz_localize(None), freq="M")
    series = pd.Series(np.arange(len(ts)), index=month_key)
    arr = series.groupby(level=0).cumcount().to_numpy()
    return np.asarray(arr, dtype=np.int64)
