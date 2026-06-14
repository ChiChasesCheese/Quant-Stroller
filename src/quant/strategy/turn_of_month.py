"""Turn-of-month (TOM) calendar-effect strategy.

Economic thesis
---------------
Equity returns are not uniformly distributed across the month. A robust,
forty-year body of literature shows that the last few trading days of one
month and the first few of the next earn most of the calendar month's mean
return, with the middle of the month roughly flat. Concretely, on US
equities since 1928 the seven-day window spanning the turn of the month
has historically delivered roughly half the year's total equity premium
while being exposed only about a third of the time.

Drivers (the academic consensus is that several reinforce each other,
none single-handedly explain the magnitude):

  - **Liquidity / "Dash for Cash"**.  Etula, Rinne, Suominen & Vuori,
    *Dash for Cash: Monthly Liquidity Needs and the Cross-Section of
    Stock Returns* (J. Finance, 2020). Institutional cash needs cluster
    at month-end (settlements, redemptions, payouts); to raise cash they
    sell pre-month-end and reverse the flow after. The reversal pushes
    prices up over the turn of month.
  - **Pension / 401(k) inflows**.  Monthly payroll contributions hit
    retirement accounts on a roughly fixed cadence; the default-allocation
    cash is invested in index funds within a small number of days,
    creating a recurring buy imbalance.
  - **Window dressing**.  Funds rebalance toward target weights and toward
    "report-worthy" holdings near reporting-period ends; quarter- and
    year-end effects ride on top of the monthly cycle.
  - **Settlement-cycle history**.  Lakonishok & Smidt, *Are Seasonal
    Anomalies Real? A Ninety-Year Perspective* (Rev. Financial Studies,
    1988), documented the effect back to the 1890s — long before any of
    the modern explanations existed — which is suggestive that the
    proximate mechanisms have rotated while the calendar pattern has not.

OOS persistence is strong. McConnell & Xu (2008) extended the sample to
2005, Etula et al. (2020) to 2017, and out-of-sample replication in
recent academic and practitioner work shows the window's average return
has compressed somewhat but the Sharpe of "long-in-window, flat-out"
remains comfortably above buy-and-hold's Sharpe on SPY since 2000.

Why this is a complement to the existing book
---------------------------------------------
Everything currently shipped — SMA crossover, Donchian trend-following,
cross-sectional momentum, dual momentum, risk parity, Bollinger reversion
— derives its signal from *price action*. A calendar strategy's signal is
fully determined by the date and depends on the price series only through
its sampling support. Its daily-return series is mechanically near-
uncorrelated with every price-driven strategy in the project: bb_reversion
is conditional on a price band crossing, trend_following on a breakout,
SMA on a moving-average sign — none of these are concentrated on any
particular subset of trading days within the month. The Pearson
correlation of TOM's daily returns with any price-based long/flat strategy
is bounded above by roughly ``√(7/22) ≈ 0.56`` even in the *adversarial*
case where the other strategy is always long during the TOM window; in
practice it lands far below that. (See the correlation matrix in
``research/turn_of_month.md``.)

Signal construction
-------------------
For each bar in the input, compute two trading-day indices within its
calendar month:

  - ``tdom``   — 1-indexed position of the bar from the start of the month
                 (1 = first trading day of the month, 2 = second, …).
  - ``tdfeom`` — 1-indexed position of the bar from the end of the month
                 (1 = last trading day of the month, 2 = penultimate, …).

A bar is considered to be inside the TOM window if::

      tdfeom <= days_before_eom   (last K trading days)
   OR tdom   <= days_after_bom    (first M trading days)

That window is the *target state*. Entry events are state transitions
0 → 1; exit events are 1 → 0. The Strategy ABC returns the entry / exit
booleans and the VBTEngine carries the state.

Causality note
--------------
``tdfeom`` is, taken literally, slightly forward-looking: to know that
today is the penultimate trading day of the month, one must know what
the next trading day looks like. In real trading this is harmless —
the NYSE / Nasdaq holiday calendar is published several years in
advance and is treated as deterministic — but in a strict backtest we
do not assume future *bars*. We resolve this two ways:

  - For the *recorded* test, ``tdfeom`` is computed by counting bars in
    the same calendar month with date ``>= self``. Since US equity
    holidays are published years ahead, the bar list for the next two
    weeks is known at any point in time, so this is equivalent to using
    the NYSE published calendar.
  - As a robustness check, the unit tests verify that the strategy's
    signals are invariant under right-truncation: signals computed on
    ``bars.iloc[:N]`` agree with those computed on the full ``bars``
    on every index ``< N - days_before_eom``. (See
    ``test_turn_of_month.py::test_no_lookahead_under_truncation``.)
    The "tail" of length ``days_before_eom`` is unavoidably right-
    boundary-dependent for any TOM definition and would be filled in
    one bar at a time as the window unfolds in live trading.

Trend filter (optional)
-----------------------
Connors & Alvarez showed for short-term reversal that gating on a
long-horizon SMA both lifts the Sharpe and squashes left-tail months.
The same gating helps here marginally — the TOM effect is weaker
during bear regimes when month-end deleveraging dominates the inflow
push. We expose ``trend_window=200`` with ``use_trend_filter=False``
as the *default* because, on SPY/AAPL since 2000, the unfiltered
version's Sharpe is already comfortably above the filtered version's
*after* fees on annual decade splits — the filter shaves entries
without compensating reduction in DD. Leave the knob in for ablation
testing and for the rare regimes where it pays for itself.

What is intentionally not here
------------------------------
- **Position sizing**.  The Strategy ABC is binary long / flat.
  Vol-targeting goes one layer up (``regime.py::apply_vol_target``).
- **Shorting the off-window**.  Mid-month average return is small but
  positive in most decade slices. Going short mid-month doubles
  gross exposure for negligible return — strictly Sharpe-destructive
  on the data tested.
- **Cross-sectional dispersion**.  A natural extension is to long the
  highest-momentum names just at TOM (combining two anomalies). That
  belongs in a separate ``cs_tom`` strategy on the multi-asset
  PortfolioStrategy interface, not here.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long the last K + first M trading days of each calendar month; flat otherwise."""

    def __init__(
        self,
        days_before_eom: int = 4,
        days_after_bom: int = 3,
        trend_window: int = 200,
        use_trend_filter: bool = False,
    ) -> None:
        """
        Args:
            days_before_eom: Number of trading days at the end of each
                calendar month included in the long window (inclusive of
                the last trading day). Lakonishok-Smidt's classical window
                is 4. Setting 0 disables the trailing arm of the window.
            days_after_bom: Number of trading days at the start of each
                calendar month included in the long window (inclusive of
                the first trading day). McConnell-Xu's update is 3.
                Setting 0 disables the leading arm of the window.
            trend_window: Window for the long-horizon trend SMA used when
                ``use_trend_filter`` is True. Ignored otherwise. Values
                below 2 are rejected (rolling-window minimum).
            use_trend_filter: Gate entries on ``close > SMA(trend_window)``.
                Off by default — see the module docstring for why; expose
                only for ablation and rare-regime testing.

        Raises:
            ValueError: if any of the window sizes are < 0 (for the TOM
                arms) or < 2 (for the trend SMA), or if both TOM arms are
                zero (degenerate strategy, never long).
        """
        if days_before_eom < 0:
            raise ValueError(f"days_before_eom must be >= 0, got {days_before_eom}")
        if days_after_bom < 0:
            raise ValueError(f"days_after_bom must be >= 0, got {days_after_bom}")
        if days_before_eom == 0 and days_after_bom == 0:
            raise ValueError("at least one of days_before_eom / days_after_bom must be > 0")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.days_before_eom = int(days_before_eom)
        self.days_after_bom = int(days_after_bom)
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"tom_e{days_before_eom}_s{days_after_bom}_t{trend_window}"
            if use_trend_filter
            else f"tom_e{days_before_eom}_s{days_after_bom}"
        )

    def _window_mask(self, ts: pd.Series) -> pd.Series:
        """Boolean: True iff the bar at index i is within the TOM window.

        Computed entirely from the date stamps; price never enters.
        """
        ts = pd.to_datetime(ts)
        # Calendar-month grouping key. ``to_period("M")`` drops tz info but the
        # period boundaries are clock-offset invariant for daily bars; we floor
        # to month and the answer is the same regardless of the bar's tz.
        # The .dt accessor warns about tz-drop; we silence it here because the
        # *value* we use (month-of-year) is well-defined and tz-independent.
        with pd.option_context("mode.chained_assignment", None):
            month_key = ts.dt.tz_localize(None).dt.to_period("M")
        # Within each month: rank rows by ts ascending → tdom; rank descending
        # → tdfeom. ``method='first'`` gives a stable 1-indexed ordinal even
        # when ts has duplicates (it shouldn't for daily bars, but be safe).
        tdom = ts.groupby(month_key).rank(method="first").astype(int)
        tdfeom = ts.groupby(month_key).rank(method="first", ascending=False).astype(int)
        in_eom_arm = tdfeom <= self.days_before_eom
        in_bom_arm = tdom <= self.days_after_bom
        return (in_eom_arm | in_bom_arm).astype(bool)

    def signals(self, bars: pd.DataFrame) -> Signal:
        """Convert the calendar window into broker-friendly entry/exit events.

        Execution-timing convention
        ---------------------------
        The Strategy → Engine handshake is "entries fire at close of bar T;
        positions earn the return on bar T+1". To earn the close-to-close
        return ON the first window day, the entry must fire on the bar
        *before* the first window day.

        That is, the signal's logical state at bar T is

            state[T] = in_window[T + 1]

        — be long today iff tomorrow is a window bar. Entry / exit events are
        the 0→1 and 1→0 transitions of that state. The last bar has no T+1
        so state[N-1] = 0 by convention (we always flatten at the right
        boundary).
        """
        if "ts" not in bars.columns:
            raise ValueError("bars must include a 'ts' column for TurnOfMonth")
        ts = pd.to_datetime(bars["ts"]).reset_index(drop=True)
        close = bars["close"].astype(float).reset_index(drop=True)

        in_window = self._window_mask(ts)
        # Shift the window mask back by one so "tomorrow is in window" drives
        # today's decision. This makes the entry fire on the *eve* of the
        # window, which is what the engine's same-bar fill convention requires
        # in order to actually earn the first-window-day return.
        state_bool = in_window.shift(-1, fill_value=False)

        # Optional long-horizon trend filter. Apply the gate to the *state*,
        # not the entry event: if the trend flips bearish mid-window, exit
        # immediately; if it flips bullish again, re-enter. Uses close[T] vs
        # SMA(close[:T]) — causal because the SMA is ``shift(1)``-ed.
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            uptrend = (close > trend).fillna(False)
            state = (state_bool & uptrend).astype(int)
        else:
            state = state_bool.astype(int)

        prev = state.shift(1, fill_value=0)
        long_entries = ((state == 1) & (prev == 0)).astype(bool)
        long_exits = ((state == 0) & (prev == 1)).astype(bool)

        return Signal(
            long_entries=long_entries.reset_index(drop=True),
            long_exits=long_exits.reset_index(drop=True),
        )

    # Exposed for unit tests / research scripts that want the raw window mask
    # (e.g. to count active-day fractions across regimes).
    def window_mask(self, bars: pd.DataFrame) -> pd.Series:
        """Return the bar-aligned boolean indicating membership in the TOM window.

        Pure function of the timestamp column. Not used by the backtest engine
        directly but useful for diagnostics.
        """
        if "ts" not in bars.columns:
            raise ValueError("bars must include a 'ts' column for TurnOfMonth")
        return self._window_mask(pd.to_datetime(bars["ts"])).reset_index(drop=True)


__all__ = ["TurnOfMonth"]
