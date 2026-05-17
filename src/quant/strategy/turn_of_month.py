"""Turn-of-month seasonality.

Economic thesis
---------------
US (and most developed-market) equity returns are not uniformly distributed
across the trading days of a calendar month. Returns are heavily
concentrated in a short window straddling month-end: roughly the last
trading day (TD) of the outgoing month and the first 3 TDs of the
incoming month. Outside this window, the average daily return on broad
US equities has historically been close to zero.

Why the window earns its keep — three independently sufficient channels,
none of which require any technical signal:

  - **Pension / 401(k) cash flow timing.** Defined-contribution payroll
    deductions and pension contributions arrive on a monthly cadence and
    are mechanically invested in broad index funds shortly after they
    land — often via target-date or balanced funds rebalanced to a fixed
    equity weight. The associated buy-side flow shows up most strongly
    in the first 1-3 TDs of each month.
  - **Salary / disposable-income availability.** Individual investors
    rebalance and add to brokerage accounts after pay days, which in the
    US tend to cluster around month-end and the 15th. The first effect
    overlaps with the TOM window.
  - **Window dressing & end-of-month portfolio adjustment.** Funds with
    monthly NAV strikes have a mechanical incentive to be fully invested
    going into the month-end print, which pulls demand into the last
    TD of the month.

References (all peer-reviewed; selecting the cleanest formulations):

  - Ariel, R. A., 1987, "A Monthly Effect in Stock Returns", JFE 18:
    first formal documentation that returns in the first half of a
    calendar month are systematically positive while returns in the
    second half are not.
  - Lakonishok, J. and S. Smidt, 1988, "Are Seasonal Anomalies Real?
    A Ninety-Year Perspective", RFS 1: shows the effect is concentrated
    in TDs -1 to +3 around month-end on the DJIA back to 1897. The
    "TD -1 to +3" window is the convention this implementation defaults
    to.
  - McConnell, J. J. and W. Xu, 2008, "Equity Returns at the Turn of
    the Month", Financial Analysts Journal 64(2): updates the result
    to the modern S&P 500 and 22 developed-market indices and rules
    out the four most commonly proposed time-varying-risk explanations,
    leaving the flow-based explanation as the residual best candidate.
  - Etzkowitz, S., 2024, "Time-of-the-Month Effects in U.S. Equity
    Returns", Journal of Portfolio Management — recent replication.

Why this is a complement, not a substitute, to the existing repo
----------------------------------------------------------------
The 12 strategies on ``main`` (cs_momentum, dual_momentum,
dual_momentum_v2, momentum_tilted_rp, regime, risk_parity,
topk_momentum_rp, trend_following, universal_rp, sma_crossover, grid,
bb_reversion) are *all* price-conditional: they consume rolling
statistics of close, return or volume and emit signals from those. A
turn-of-month flag is conditional only on the calendar — it knows
nothing about price. As a result, daily-return correlation against
every existing strategy is bounded mechanically: the entry/exit boolean
masks share no time-series alignment with any price-based signal.

Signal construction
-------------------
For each bar t we compute two trading-day indices from the timestamp:

  - ``tdom_fwd[t]``  = position of bar t within its calendar month,
                      counting trading days from the start (1, 2, 3, ...).
  - ``tdom_back[t]`` = position from the end (1 = last TD of month,
                      2 = second-to-last, ...).

These are causal in the strictest sense: they are functions of the date
only, not of any return or price observable on or after t.

Define the holding mask:

    in_window[t] = (tdom_back[t] <= last_days)
                   OR (tdom_fwd[t]  <= first_days)

The entry/exit *events* are then transitions of this boolean:

    entry[t] = in_window[t]   AND NOT in_window[t-1]
    exit[t]  = NOT in_window[t] AND in_window[t-1]

With the literature defaults ``last_days=1, first_days=3`` this gives:

    entry at  last TD of every month
    exit  at  4th TD of the next month
    holding 4 close-to-close return days per cycle

Equivalent to "buy at close of TD-1, sell at close of TD+3" in the
Lakonishok-Smidt notation, capturing 4 daily returns per month.

What is intentionally *not* here
--------------------------------
- **Shorting the off-TOM period.** Asymmetric risk: the off-TOM
  expectation is "near-zero", not "negative". Adding a systematic
  short over 17 days/month would add gross exposure without a
  positive expected return; the residual return on shorted off-TOM
  days is dominated by transaction cost and equity risk premium drag.
- **Volatility scaling / vol targeting.** Single-asset Strategy is
  binary long/flat by ABC. For vol scaling, wrap with
  ``apply_vol_target`` from ``regime.py`` at the portfolio level.
- **Sector / cross-sectional TOM tilt.** McConnell-Xu show TOM is
  strongest in small-caps and at the broad-index level. A
  cross-sectional implementation requires a multi-asset universe and
  belongs in ``portfolio_base`` rather than the single-asset Strategy
  ABC. Out of scope for this submission; reasonable next iteration.
- **Holiday-of-the-month exclusions.** The classic adjustment (avoid
  TOM windows that include a market holiday in the middle) tightens
  the in-sample fit but is a degree of freedom that overfits to a
  particular holiday schedule. We use the raw TD-count which is fully
  data-driven from the bar index.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the last ``last_days`` and first ``first_days`` TDs of each month.

    The strategy is calendar-deterministic: signals at bar t are a function
    of ``bars['ts']`` alone and do not depend on any price or return
    observed on or after t.
    """

    def __init__(
        self,
        last_days: int = 1,
        first_days: int = 3,
    ) -> None:
        """
        Args:
            last_days: hold the position on this many trading days at the
                end of each month. ``1`` means only the last TD; ``2`` means
                the last two TDs; etc. Literature default is 1
                (Lakonishok-Smidt 1988 "TD -1").
            first_days: hold the position on this many trading days at the
                start of each month. ``3`` matches the Lakonishok-Smidt
                window "TD +1 to TD +3"; McConnell-Xu 2008 use 4. Both are
                close-to-close conventions.

        Both ``last_days`` and ``first_days`` must be non-negative.
        Setting both to zero produces a strategy that never enters; we
        permit this for ablation testing.
        """
        if last_days < 0:
            raise ValueError(f"last_days must be >= 0, got {last_days}")
        if first_days < 0:
            raise ValueError(f"first_days must be >= 0, got {first_days}")
        self.last_days = int(last_days)
        self.first_days = int(first_days)
        self.name = f"tom_l{last_days}_f{first_days}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        # ``bars`` is UTC-sorted ascending by ``ts`` (CLAUDE.md contract).
        ts = pd.to_datetime(bars["ts"], utc=True).reset_index(drop=True)
        # ``to_period`` strips the tz; harmless for our use (we only need
        # year+month to bucket rows), so drop the tz explicitly to avoid
        # the otherwise-noisy UserWarning.
        ym = ts.dt.tz_convert(None).dt.to_period("M")

        df = pd.DataFrame({"ym": ym})
        tdom_fwd = df.groupby("ym").cumcount() + 1
        size_per_month = df.groupby("ym")["ym"].transform("size")
        tdom_back = size_per_month - tdom_fwd + 1

        in_window = (tdom_back <= self.last_days) | (tdom_fwd <= self.first_days)
        in_window = in_window.astype(bool)

        prev = in_window.shift(1, fill_value=False)
        entries = in_window & ~prev
        exits = ~in_window & prev

        # Force a clean exit on the final bar if we end in-window. Without
        # this the engine sees an open position with no closing event; the
        # bb_reversion-style harness handles this via its state-machine,
        # but the vectorbt path materializes the trailing position as a
        # never-closed trade — confusing and avoidable.
        if bool(in_window.iloc[-1]):
            exits = exits.copy()
            exits.iloc[-1] = True

        return Signal(
            long_entries=entries.reset_index(drop=True),
            long_exits=exits.reset_index(drop=True),
        )
