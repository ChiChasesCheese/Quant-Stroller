"""Time-series momentum (TSMOM) with a multi-horizon ensemble and hysteresis.

Economic thesis
---------------
The persistence of an asset's own past return is one of the longest-running
anomalies in empirical finance. The canonical reference is

  Moskowitz, Ooi, Pedersen (2012), "Time Series Momentum", JFE 104, 228-250.

They document that the *sign of the past 12-month return* significantly
predicts the next month's return across 58 instruments — equity indices,
bond futures, currencies, commodities — over four decades. Hurst, Ooi,
Pedersen (2017) extend the result to a 137-year window and find that the
edge is stable across centuries. AQR's flagship "Managed Futures" fund is
built around exactly this construction.

The economic interpretation is twofold:

  - **Behavioral**: investors anchor to past prices and update slowly. A
    rally that "should" be priced in over a week takes months. The lag
    creates a positive autocorrelation in returns over 1-12 month
    horizons (and a slight reversal at very short and very long horizons,
    which is why we steer clear of <1m and >18m).
  - **Risk-based**: persistent drifts in macro factors (rates, growth,
    inflation surprises) take quarters to fully propagate into asset
    prices. TSMOM is a way to passively ride those drifts.

Why this is distinct from the trend-following lineage already in the repo
-------------------------------------------------------------------------
The repository ships three procyclical strategies on single assets or
portfolios:

  - ``sma_crossover``: a single-pair MA cross. The signal is a *level*
    relation — fast SMA above slow SMA. Two parameters, one horizon.
  - ``trend_following``: Donchian-channel breakout (Turtle / Dennis-
    Eckhardt). The signal is an *event* — close exceeds prior N-day high.
    Single horizon. Long-or-flat per asset.
  - ``dual_momentum_v2``: cross-sectional rank ensemble. Ranks assets
    against each other, holds the top K. Portfolio-level only.

TSMOM, in contrast, is

  - **A signed-return vote across multiple horizons** (default 21, 63,
    126, 252 bars ≈ 1M / 3M / 6M / 12M). Each horizon contributes a
    binary vote: ``sign(close[t] / close[t-L] - 1)``. We go long when at
    least ``entry_votes`` horizons are positive and exit when fewer than
    ``exit_votes`` are positive. With defaults (entry=3, exit=2 of 4),
    the strategy enters only when there is broad cross-timescale
    agreement on a rally and exits only when that agreement has materially
    weakened.

  - **Per-asset and binary** (long/flat). Compatible with the single-
    asset ``Strategy`` ABC. Works identically on equities, FX, and
    commodities, so we can run the same code on EUR/USD and S&P 500
    without retuning.

  - **Hysteresis**: ``entry_votes > exit_votes``. This is the critical
    robustness lever — without it, a vote flipping back and forth on
    the threshold churns trades. With it, the system "wakes up" decisively
    and "sleeps" decisively. Same idea as a Schmitt trigger.

What is intentionally *not* here
--------------------------------
- **Short side.** TSMOM is symmetric in principle (sign predicts in both
  directions), but the ``Strategy`` ABC and ``VBTEngine`` in this repo
  are long-only. Shorting an equity index has structurally different
  borrow / margin cost; we leave it for a portfolio-level wrapper.
- **Volatility scaling.** Moskowitz et al. size by 1/realised-vol to
  equalise risk contribution across instruments. That belongs at the
  *portfolio* level (see ``apply_vol_target``), not inside a single-asset
  signal generator. Mixing it in here would make this strategy
  un-comparable to ``bb_reversion`` and the others.
- **Lookback search.** The default ``(21, 63, 126, 252)`` is the
  Moskowitz / AQR canon and predates any backtest in this repo by a
  decade. We do *not* tune over it. The robustness section in
  ``research/ts_momentum.md`` records the ablations explicitly.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TSMomentum(Strategy):
    """Multi-horizon time-series momentum (long-or-flat, single asset).

    For each lookback L in ``lookbacks`` and each bar ``t``, compute the
    causal vote ``sign(close[t-1] / close[t-1-L] - 1) > 0``. The position
    enters when at least ``entry_votes`` lookbacks vote yes and exits when
    fewer than ``exit_votes`` vote yes.

    The ``shift(1)`` step ensures that the return windows used at ``t`` are
    strictly backward-looking — same discipline as ``bb_reversion``.
    """

    def __init__(
        self,
        lookbacks: tuple[int, ...] = (21, 63, 126, 252),
        entry_votes: int = 3,
        exit_votes: int = 2,
    ) -> None:
        """
        Args:
            lookbacks: trailing windows in bars over which we measure the
                sign of past return. Default is the AQR/Moskowitz canon
                ``(21, 63, 126, 252)`` ≈ 1M/3M/6M/12M on a daily calendar.
                For a crypto 365-day calendar, pass roughly
                ``(30, 90, 180, 365)``. Must contain at least one entry.
            entry_votes: number of lookbacks that must agree (positive
                past return) for the position to flip from flat to long.
                Must be in ``[1, len(lookbacks)]``. Default 3 of 4 imposes
                a strong consensus requirement.
            exit_votes: number of lookbacks that must still agree for the
                position to remain long. When fewer than this many remain
                positive we flip back to flat. Must satisfy
                ``0 <= exit_votes < entry_votes`` (strict hysteresis;
                ``exit_votes == entry_votes`` would oscillate on the
                boundary). Default 2 of 4 lets us tolerate a single
                horizon flipping without churning the trade.
        """
        if not lookbacks:
            raise ValueError("lookbacks must be non-empty")
        if any(int(L) < 2 for L in lookbacks):
            raise ValueError(f"all lookbacks must be >= 2, got {lookbacks}")
        n_lk = len(lookbacks)
        if not (1 <= int(entry_votes) <= n_lk):
            raise ValueError(f"entry_votes must be in [1, {n_lk}], got {entry_votes}")
        if not (0 <= int(exit_votes) < int(entry_votes)):
            raise ValueError(
                f"exit_votes must satisfy 0 <= exit_votes < entry_votes "
                f"({entry_votes}); got {exit_votes}"
            )
        self.lookbacks = tuple(int(L) for L in lookbacks)
        self.entry_votes = int(entry_votes)
        self.exit_votes = int(exit_votes)
        self.name = (
            f"tsmom_lk{'_'.join(str(L) for L in self.lookbacks)}"
            f"_e{self.entry_votes}_x{self.exit_votes}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)

        # ---- Per-horizon vote: sign of (close[t-1] / close[t-1-L] - 1) > 0.
        # Computed as pct_change(L).shift(1) so the comparison uses no data
        # from bar t itself. NaN where the window is not yet defined.
        votes = pd.DataFrame(
            {f"L{L}": close.pct_change(L).shift(1) > 0 for L in self.lookbacks},
            index=close.index,
        )
        # Where pct_change is NaN, the > 0 comparison is False. That's
        # the right behavior at the warmup — no horizon can vote yes
        # until it has data, so the position stays flat by default.
        n_yes = votes.sum(axis=1).astype(int)

        entry_event = n_yes >= self.entry_votes
        # A bar is "still long" iff the vote count is at or above exit_votes.
        # The complement is the desired-exit condition.
        exit_event = n_yes < self.exit_votes

        # ---- Vectorized scan: entry takes priority on tied bars.
        # entry_event[t] True  -> state = 1
        # exit_event[t] True   -> state = 0
        # else                 -> ffill previous
        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        state_events = state_events.mask(exit_event, 0.0)
        state_events = state_events.mask(entry_event, 1.0)
        state = state_events.ffill().fillna(0.0)

        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
