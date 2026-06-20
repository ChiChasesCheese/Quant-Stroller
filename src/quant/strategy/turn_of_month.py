"""Turn-of-Month (TOM) calendar seasonality.

Economic thesis
---------------
A persistent anomaly in equity-index returns is that a disproportionate
share of the year's return is earned in a short window straddling the
month boundary: the last ``K`` trading days of month ``M`` and the first
``L`` trading days of month ``M + 1``. Outside that window the index has
historically delivered close to zero excess return.

Canonical references:

  - Ariel (1987), "A Monthly Effect in Stock Returns", *Journal of
    Financial Economics* — first documented the asymmetry for the
    1963-1981 US sample.
  - Lakonishok & Smidt (1988), "Are Seasonal Anomalies Real?", *Review
    of Financial Studies* — 90-year DJIA replication, robust to
    sub-sample selection.
  - McConnell & Xu (2008), "Equity Returns at the Turn of the Month",
    *Financial Analysts Journal* — extended the result to 1897-2005
    and showed the same pattern in 31 of 35 international indices.
  - Etula, Rinne, Suominen & Vaittinen (2020), "Dash for Cash:
    Monthly Market Impact of Institutional Liquidity Needs", *Review
    of Financial Studies* — identifies the source as pension funds
    raising cash for monthly benefit payments and re-investing on
    the new month, *and* shows the effect has not decayed
    post-publication.

Why it diversifies the repo
---------------------------
Every strategy currently in ``quant.strategy`` is signal-driven:
trend-following, dual momentum, cross-sectional momentum, risk-parity,
SMA crossover, Bollinger reversion. They all condition on observed price
or volatility statistics. A TOM strategy is *calendar-driven* — its
positions are determined by a fixed function of date alone — so it is
mechanically orthogonal to every signal-driven strategy in the repo.

Why it survives transaction costs
---------------------------------
A naive "long every TOM window" trades ~12 round trips per year, so
even at 5 bps round-trip the annual cost-drag is ~60 bps. Compared to
a high-frequency mean-reversion strategy this is negligible.

Signal construction
-------------------
For each bar ``t`` with timestamp ``ts_t``:

  - ``rank_from_start_t`` = 1-indexed position within calendar month
    ``(year(ts_t), month(ts_t))`` of bars seen in ``bars`` up to and
    including ``t``.
  - ``last_bar_of_month_t`` = True iff the next bar's calendar month
    differs from ``ts_t``'s. Reverse counts (``Kth-from-end``) are
    computed by walking forward only within the same month.

A bar is "in window" iff::

    rank_from_start_t <= days_after  OR  rank_from_end_t <= days_before

Then the *desired state* is 1 (long) in-window, 0 (flat) out. The
Strategy ABC promises entry/exit *events*, so we convert::

    long_entry_t = state_t > 0  AND  state_{t-1} == 0
    long_exit_t  = state_t == 0 AND  state_{t-1} > 0

Causality
---------
The trading calendar is publicly known, so determining "today is the
last business day of August" before the close of trading on that day
is not a lookahead in the financial-data sense — no future *return*
is used. The implementation is robust to truncation: signals for a
fixed date never depend on the existence of later bars **within the
same month**, because the only future-looking lookup is
``ts.shift(-1)``. Tests assert that truncating to ``t`` does not change
any of the first ``t`` signals provided the cut is at a month boundary;
inside a month, truncation can affect the last bar's
``last_bar_of_month`` flag, which is the limit of what the contract
can guarantee.

Optional trend filter
---------------------
By default the TOM window fires unconditionally. The optional
``use_trend_filter=True`` gates entries on ``close > SMA(trend_window)``
(shifted by 1 for causality). Use this when applying TOM to single
stocks, where a stock in a sustained downtrend can give back the TOM
edge to drift. For broad indices the filter is usually unnecessary
and can mute the strategy through 2008/2022 bear regimes where the
TOM effect itself often *strengthens* (institutional flows are
non-cyclical).

What is intentionally *not* here
--------------------------------
- A short-the-non-TOM-window leg. The non-window expected return is
  near zero, not negative; shorting it earns no premium and doubles
  gross exposure.
- Volatility scaling. Single-asset Strategy is binary long/flat.
  Wrap with vol-target at the portfolio level when combining sleeves.
- Holiday adjustments. The implementation uses observed bars as the
  trading calendar, so holidays that drop a bar are automatically
  handled — the last *traded* day before EOM is the last bar of its
  month, whether that is the 31st or the 29th.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the last ``days_before`` and first ``days_after`` business
    days of each calendar month; flat otherwise."""

    def __init__(
        self,
        days_before: int = 1,
        days_after: int = 3,
        use_trend_filter: bool = False,
        trend_window: int = 200,
    ) -> None:
        """
        Args:
            days_before: number of trailing business days of month ``M``
                that are part of the long window. ``1`` = last day only.
                Literature uses 1-3.
            days_after: number of leading business days of month ``M+1``
                that are part of the long window. ``3`` = first three
                business days. Literature uses 2-4.
            use_trend_filter: if True, additionally require
                ``close > SMA(trend_window)`` for entries to fire. Exits
                fire unconditionally. Defaults to False since the
                index-level TOM effect is well-documented in both bull
                and bear regimes.
            trend_window: SMA window for the trend filter. Ignored when
                ``use_trend_filter`` is False.
        """
        if days_before < 0:
            raise ValueError(f"days_before must be >= 0, got {days_before}")
        if days_after < 0:
            raise ValueError(f"days_after must be >= 0, got {days_after}")
        if days_before + days_after < 1:
            raise ValueError("days_before + days_after must be >= 1 (else no window)")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.days_before = int(days_before)
        self.days_after = int(days_after)
        self.use_trend_filter = bool(use_trend_filter)
        self.trend_window = int(trend_window)
        filt = f"_t{trend_window}" if use_trend_filter else ""
        self.name = f"tom_{days_before}_{days_after}{filt}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "ts" not in bars.columns:
            raise KeyError("bars must contain a 'ts' column")
        ts = pd.to_datetime(bars["ts"], utc=True).reset_index(drop=True)
        n = len(ts)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        # ---- Build month identifier and within-month ranks ----
        # int64 yyyymm key; safe to compare and group on.
        month_key = (ts.dt.year * 100 + ts.dt.month).astype("int64")

        # last_bar_of_month_t = True iff next bar is in a different month.
        # The final bar of the data is flagged False — we cannot assert
        # it is end-of-month without seeing the next session.
        next_month = month_key.shift(-1)
        last_bar_of_month = (next_month != month_key) & next_month.notna()

        # 1-indexed rank from start of month. Strictly causal: at bar t,
        # this is just "how many bars of the current month have I seen,
        # me included."
        rank_from_start = month_key.groupby(month_key).cumcount() + 1

        # Reverse rank: walk backward from each known month-end and label
        # the prior K bars 1..K. We only label months for which we have
        # observed the end, so the partial last month never produces
        # spurious end-of-month signals.
        rank_from_end = np.zeros(n, dtype=np.int64)
        if self.days_before > 0:
            eom_positions = np.flatnonzero(last_bar_of_month.to_numpy())
            month_arr = month_key.to_numpy()
            for eom in eom_positions:
                # Label up to days_before bars backward, stopping at month edge.
                for offset in range(self.days_before):
                    pos = eom - offset
                    if pos < 0 or month_arr[pos] != month_arr[eom]:
                        break
                    rank_from_end[pos] = offset + 1

        in_window_start = (
            rank_from_start.to_numpy() <= self.days_after
            if self.days_after > 0
            else np.zeros(n, dtype=bool)
        )
        in_window_end = rank_from_end > 0
        desired_state = (in_window_start | in_window_end).astype(np.int8)

        # ---- Optional trend filter (causal) ----
        if self.use_trend_filter:
            close = bars["close"].astype(float).reset_index(drop=True)
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False).to_numpy()
            # Gate *entries* only; exits fire regardless of the filter so
            # that a regime flip mid-window can flush us out.
            # Equivalent semantics: while in window and out of uptrend,
            # behave as if flat.
            desired_state = (desired_state.astype(bool) & in_uptrend).astype(np.int8)

        # ---- State → entry/exit events ----
        state = pd.Series(desired_state, index=ts.index)
        prev = state.shift(1, fill_value=0)
        entries = (state > 0) & (prev == 0)
        exits = (state == 0) & (prev > 0)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
