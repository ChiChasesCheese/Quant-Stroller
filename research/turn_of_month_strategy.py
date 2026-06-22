"""Turn-of-Month seasonality: be long during the month-end / month-start window.

Status (2026-06-22): **REJECTED** as a production strategy. Empirical
validation on traditional markets (SPY, EUR/USD, USD/JPY, GBP/USD,
2010-2026) gave OOS Sharpe between -0.52 and +0.35 — well below the
1.0 hurdle. The McConnell-Xu effect was real in the 2000-2009 sample
(SPY Sharpe +0.59) but has decayed to near-zero in 2015-2026 data.
This file is kept under ``research/`` rather than ``src/quant/strategy``
because the implementation is correct, well-tested, and useful as a
calendar-effect scaffold for future seasonality work (FOMC drift,
turn-of-quarter, intra-month patterns). See
``research/rejected/turn_of_month.md`` for the full negative result.

Economic thesis
---------------
US equity (and to a lesser extent G10 FX) prices exhibit a robust,
multi-decade tendency to drift higher in a narrow window straddling the
end of one calendar month and the start of the next. The canonical
references:

  - Ariel (1987) "A Monthly Effect in Stock Returns" — first systematic
    documentation that the second half of each month and the first few
    days of the next concentrate most of S&P 500 monthly return.
  - Lakonishok-Smidt (1988) "Are seasonal anomalies real?" — confirms
    the pattern survives the standard battery of robustness checks.
  - McConnell-Xu (2008) "Equity Returns at the Turn of the Month" — the
    modern reference. They show that the *entire* equity risk premium
    from 1926-2005 was earned during the 4-day window of [last trading
    day of month, first 3 trading days of next month]. Returns outside
    that window are statistically zero. The effect persists across
    sub-periods, across size/style buckets, and (importantly) across
    international developed markets.
  - Etula, Rinne, Suominen, Vaittinen (2020) "Dash for Cash" — proposes
    the causal mechanism: end-of-month institutional rebalancing
    (pension contributions, money-market fund redemptions, payroll-day
    401(k) contributions, mutual-fund cash-buffer top-ups) creates a
    predictable, structural buy-side flow into equities concentrated in
    the last/first few trading days. The flow is *forced*, not
    discretionary — so the effect is not arbitraged away even after
    publication, in the same way that index-rebalance flows are not.

The economic story is clean and the empirical record is unusually
robust by anomaly-literature standards: the effect was first
documented in 1987, formally re-confirmed in 2008, and the underlying
mechanism (institutional cash flows) has if anything *grown* since
then with the rise of 401(k) and target-date funds.

Why this is a complement, not a substitute, to existing strategies
------------------------------------------------------------------
The repository already ships:

  - Momentum / trend (cs_momentum, dual_momentum, trend_following,
    sma_crossover, ...). All make money when prices trend; bleed in
    chop.
  - Mean reversion (bb_reversion, grid). All make money when prices
    snap back from extension; bleed in trends.

Turn-of-month is *orthogonal* to both. The signal is a deterministic
function of the calendar — not of past prices — so by construction its
daily-return correlation with any price-based strategy is bounded by
the share of time the two are simultaneously long. With ~4 active days
per month (~20% of trading days), the correlation ceiling against any
always-long benchmark is roughly 0.45, and against a switch-on/switch-
off momentum signal it is materially lower.

Signal construction
-------------------
For an input bar panel with timestamps ``ts``:

  1. Compute, per row, two integers:
        from_start = trading-day index within month (0 = first trading day)
        from_end   = trading-day index from end of month (0 = last trading day)
  2. A row is in the turn-of-month window if::

        (from_end < days_pre_eom)  OR  (from_start < days_post_bom)

  3. Convert the boolean window mask into entry / exit events: entry
     fires the first bar inside the window, exit fires the first bar
     outside it.

The classic McConnell-Xu spec is ``days_pre_eom = 1, days_post_bom = 3``
which gives a 4-day window centred on month-end. Both are tunable;
defaults are literature-fixed, not tuned to backtest performance on
this repo's data.

Optional trend filter
---------------------
``use_trend_filter=True`` (default for the long-only equity case) gates
entries on the bars being above a long-term SMA. This is Connors-style
regime conditioning: turn-of-month works in normal-to-bull regimes
(when institutional cash flows are net positive) and fails in deep
bear regimes (when redemptions overwhelm contributions). On FX the
trend filter is less informative — there is no equivalent "drift" — so
the strategy is typically run with ``use_trend_filter=False`` for
currency pairs.

What is intentionally *not* here
--------------------------------
- Volatility-scaled position sizing. Single-asset ``Strategy`` is
  binary long/flat. For vol scaling, wrap with ``apply_vol_target``
  from ``regime.py`` at the portfolio level.
- A short-side counterpart ("be short in the middle of the month").
  McConnell-Xu document that mid-month returns are statistically zero,
  not negative — so a short leg would just bleed costs.
- FOMC-window add-ons. A separate Lucca-Moench style FOMC-drift
  strategy is a clean candidate for a future strategy; mixing it in
  here would conflate two independent calendar effects.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

# Allow running this file from anywhere by adding the repo's src/ to the path.
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from quant.strategy.base import Signal, Strategy  # noqa: E402


class TurnOfMonth(Strategy):
    """Long during the turn-of-month window; flat otherwise.

    Args:
        days_pre_eom: number of trailing trading days at the end of each
            month to be long. ``1`` = just the last trading day of the
            month. Must be ``>= 0``. The McConnell-Xu (2008) value is 1.
        days_post_bom: number of leading trading days at the start of
            each month to be long. ``3`` = the first three trading days.
            Must be ``>= 0``. The McConnell-Xu value is 3.
        use_trend_filter: if True, gate entries on ``close > SMA(trend_window)``
            evaluated causally. Suppresses turn-of-month entries during
            structural bear regimes where institutional redemptions
            dominate contributions. Default True (correct for US equity).
            Set False for currency pairs where there is no equivalent
            drift / regime signal.
        trend_window: SMA window for the trend filter. 200 is the
            literature standard (Connors 200-day rule).
    """

    def __init__(
        self,
        days_pre_eom: int = 1,
        days_post_bom: int = 3,
        use_trend_filter: bool = True,
        trend_window: int = 200,
    ) -> None:
        if days_pre_eom < 0:
            raise ValueError(f"days_pre_eom must be >= 0, got {days_pre_eom}")
        if days_post_bom < 0:
            raise ValueError(f"days_post_bom must be >= 0, got {days_post_bom}")
        if days_pre_eom == 0 and days_post_bom == 0:
            raise ValueError("at least one of days_pre_eom, days_post_bom must be > 0")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.days_pre_eom = int(days_pre_eom)
        self.days_post_bom = int(days_post_bom)
        self.use_trend_filter = bool(use_trend_filter)
        self.trend_window = int(trend_window)
        suffix = f"_t{trend_window}" if use_trend_filter else "_NOFILTER"
        self.name = f"tom_pre{days_pre_eom}_post{days_post_bom}{suffix}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        ts = pd.to_datetime(bars["ts"])
        # Group key = (year, month). Strip tz before ``to_period`` to
        # silence pandas' "dropping timezone information" UserWarning —
        # we only care about the calendar month, which is unaffected by
        # the (consistent, daily) tz offset of the bars.
        ts_naive = ts.dt.tz_localize(None) if ts.dt.tz is not None else ts
        ym = ts_naive.dt.to_period("M").reset_index(drop=True)

        # Per-row position within its month group, in trading-day units.
        # cumcount() gives 0 for the first row of the group; with
        # ascending=False it gives 0 for the last row. We need both.
        df = pd.DataFrame({"ym": ym})
        from_start = df.groupby("ym").cumcount()
        from_end = df.groupby("ym").cumcount(ascending=False)

        in_window = (from_end < self.days_pre_eom) | (from_start < self.days_post_bom)

        # ---- Optional trend filter ----
        # Causal SMA: today's close is NOT in the window we compare to,
        # achieved by shifting the SMA by 1 bar. Same discipline as
        # bb_reversion and trend_following.
        if self.use_trend_filter:
            close = bars["close"].astype(float).reset_index(drop=True)
            sma = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > sma).fillna(False)
            in_window = in_window & in_uptrend

        # ---- Convert mask → entry / exit events ----
        # Entry fires the first bar we transition flat → in-window.
        # Exit fires the first bar we transition in-window → flat.
        state = in_window.astype(bool).reset_index(drop=True)
        prev = state.shift(1, fill_value=False)
        entries = state & ~prev
        exits = ~state & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
