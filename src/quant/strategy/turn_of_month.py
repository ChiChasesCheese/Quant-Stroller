"""Turn-of-Month (TOM) seasonality strategy.

Economic thesis
---------------
US equity returns are *not* uniformly distributed across the trading month.
A persistent, decades-old anomaly is that a disproportionate share of the
total positive return accrues in the small window around the calendar-month
boundary: roughly the last trading day of the month and the first 3-4
trading days of the next month. Concretely:

  - Ariel (1987), "A Monthly Effect in Stock Returns", JFE: documents
    that the cumulative return in the second half of the trading month is
    *negative on average* across 1963-1981, while the first half captures
    all of the positive drift.
  - Lakonishok & Smidt (1988), "Are Seasonal Anomalies Real?", RFS:
    extends to 90 years (1897-1986) of the DJIA — the turn-of-month effect
    is the *most consistent* of the seasonal anomalies they study.
  - McConnell & Xu (2008), "Equity Returns at the Turn of the Month",
    FAJ: a clean modern re-test. From 1926-2005, ~87% of the total
    cumulative return of the CRSP value-weighted index is earned in the
    four days t=-1 to t=+3 (last trading day of month + first three of
    next month). The rest of the month, in aggregate, earns nothing.
  - Etula-Rinne-Suominen-Vaittinen (2020), "Dash for Cash: Monthly
    Liquidity Needs and the Cross-Section of Stock Returns": ties the
    effect to pension-fund and 401(k) salary-deferral inflows that
    concentrate near month-end, plus institutional window-dressing,
    plus the calendar concentration of dividends and coupon payments.

Why this complements the rest of the repository
-----------------------------------------------
Every existing strategy keys off **price dynamics**:

  - Donchian / SMA crossover / multi-asset momentum (trend_following,
    sma_crossover, cs_momentum, dual_momentum*, momentum_tilted_rp,
    topk_momentum_rp): "price went up, follow it".
  - Risk parity / universal_rp / regime: vol-based weighting.
  - bb_reversion: oversold price → bounce.
  - grid: price-band oscillation.

None of them are *calendar-based*. TOM trades a fixed-by-construction
window: the signal at bar t depends only on t's calendar date and the
trading-day schedule of the bars frame — never on price. By construction
this gives an alpha source that is mechanically orthogonal to price-action
strategies, so even a modest stand-alone Sharpe is a real diversifier.

Signal construction
-------------------
Two configurable window widths control the long-only state:

  - ``days_before_eom``: number of trading days at the *end* of each
    calendar month that count as TOM (default 1 = just the last day).
  - ``days_after_bom``: number of trading days at the *start* of each
    calendar month that count as TOM (default 4 = first four days,
    inclusive of day 1 = "day 0" in McConnell-Xu's notation).

The literature default is ``-1 to +3`` in McConnell-Xu's labeling, which
maps to ``days_before_eom=1, days_after_bom=4`` here (the first 4 trading
days of the new month, with day 1 being "day 0" in McConnell-Xu).

Optional regime gate
--------------------
``use_trend_filter=True`` requires close > SMA(``trend_window``) for *new
entries* into the TOM window. The pure TOM anomaly survives this filter
in literature (see McConnell-Xu §4); the filter mainly trims drawdowns
in bear markets like 2008 where every kind of long-only window-trading
loses money. We default it ON to mirror the discipline used in
``bb_reversion.py``.

Causality
---------
The TOM mask uses ``groupby(month).cumcount(ascending=False)`` to find each
bar's *backward* rank within its calendar month. This means the signal at
bar t depends on the trading-day schedule of the entire month, including
days after t. That is **calendar look-ahead**, not **price look-ahead**:
the holiday-and-weekend schedule of US equity markets is known in advance,
so a real trader places the TOM order on day t knowing the upcoming dates.
The trend-filter SMA, when enabled, is strictly causal (rolling mean up
to t-1).

The unit tests assert price-look-ahead invariance directly: perturb prices
after some cut date → signal series is unchanged.

What is intentionally *not* here
--------------------------------
- Anti-TOM shorts (selling mid-month). The mid-month flat-to-mildly-
  negative drift survives in some windows but historically has a worse
  Sharpe than the long-side TOM trade and would double turnover. Spot
  equity portfolios rarely run a synthetic short.
- Vol-scaled sizing. The Strategy ABC is binary long/flat. Apply
  ``apply_vol_target`` at the portfolio level if you want it.
- Earnings-aware exclusions. PEAD effects (Bernard-Thomas 1989) overlap
  TOM only weakly on broad-index returns; single-stock applications
  would benefit from a separate earnings-blackout module which is
  out of scope here.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the turn-of-month window; flat otherwise.

    The TOM window is the union of the last ``days_before_eom`` trading
    days of each calendar month and the first ``days_after_bom`` trading
    days of the next calendar month.
    """

    def __init__(
        self,
        days_before_eom: int = 1,
        days_after_bom: int = 4,
        trend_window: int = 200,
        use_trend_filter: bool = True,
    ) -> None:
        """
        Args:
            days_before_eom: number of last trading days of each month that
                count as TOM. ``0`` means none (no end-of-month leg).
            days_after_bom: number of first trading days of each month that
                count as TOM. ``0`` means none (no beginning-of-month leg).
            trend_window: rolling window of the trend SMA. Only used if
                ``use_trend_filter=True``.
            use_trend_filter: gate entries on close > SMA(``trend_window``).
                When False, the strategy is unconditional TOM — kept for
                ablation, not recommended for live use because of 2008-style
                tail risk.
        """
        if days_before_eom < 0:
            raise ValueError(f"days_before_eom must be >= 0, got {days_before_eom}")
        if days_after_bom < 0:
            raise ValueError(f"days_after_bom must be >= 0, got {days_after_bom}")
        if days_before_eom + days_after_bom == 0:
            raise ValueError("at least one of days_before_eom / days_after_bom must be > 0")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.days_before_eom = int(days_before_eom)
        self.days_after_bom = int(days_after_bom)
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"tom_{days_before_eom}_{days_after_bom}_t{trend_window}"
            if use_trend_filter
            else f"tom_{days_before_eom}_{days_after_bom}_NOFILTER"
        )

    @staticmethod
    def tom_mask(ts: pd.Series, days_before_eom: int, days_after_bom: int) -> pd.Series:
        """Boolean mask: True on bars inside the TOM window.

        ``ts`` is treated as a sequence of *trading-day* timestamps, sorted
        ascending. The trading-day rank within each calendar month is the
        bar's position in the input (1-indexed) when grouped by ``year-month``.
        End-of-month rank uses ``cumcount(ascending=False)`` — i.e. it
        consults the full set of bars in the same calendar month, including
        bars after the current one. This is calendar look-ahead, not price
        look-ahead, and is acceptable because the holiday calendar is known
        in advance.
        """
        ts = pd.to_datetime(ts).reset_index(drop=True)
        # Tz-safe month grouping key (year * 100 + month). Avoids the
        # to_period("M") tz-drop warning.
        month_keys = pd.Series(ts.dt.year.to_numpy() * 100 + ts.dt.month.to_numpy(), index=ts.index)
        rank_asc = month_keys.groupby(month_keys).cumcount() + 1
        rank_desc = month_keys.groupby(month_keys).cumcount(ascending=False) + 1
        in_eom = (
            rank_desc <= days_before_eom
            if days_before_eom > 0
            else pd.Series(False, index=ts.index)
        )
        in_bom = (
            rank_asc <= days_after_bom if days_after_bom > 0 else pd.Series(False, index=ts.index)
        )
        return (in_eom | in_bom).astype(bool)

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        close = bars["close"].astype(float).reset_index(drop=True)
        ts = bars["ts"].reset_index(drop=True)

        # ---- Pure calendar mask: True in TOM window, False outside. ----
        in_window = self.tom_mask(ts, self.days_before_eom, self.days_after_bom)

        # ---- Optional trend filter (causal SMA, shifted). ----
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
            # The filter only gates *new entries*; once long, we stay long
            # through the rest of the TOM window even if the trend filter
            # would flip below us mid-window. This matches the discipline
            # in bb_reversion.py: filter is for entry, not exit.
            state = pd.Series(0, index=close.index, dtype=int)
            cur = 0
            window_arr = in_window.to_numpy()
            uptrend_arr = in_uptrend.to_numpy()
            state_arr = np.zeros(n, dtype=np.int8)
            for t in range(n):
                if window_arr[t]:
                    if cur == 1:
                        # already in TOM window — stay
                        pass
                    else:
                        # new TOM window — require trend filter to enter
                        if uptrend_arr[t]:
                            cur = 1
                else:
                    cur = 0
                state_arr[t] = cur
            state = pd.Series(state_arr, index=close.index, dtype=int)
        else:
            state = in_window.astype(int)

        # ---- Translate state into entry / exit events. ----
        prev = state.shift(1, fill_value=0)
        entries = (state == 1) & (prev == 0)
        exits = (state == 0) & (prev == 1)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
