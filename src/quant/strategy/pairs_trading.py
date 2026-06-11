"""Statistical-arbitrage pairs trading with z-score reversion + hysteresis.

Economic thesis
---------------
Two assets that share a common stochastic driver (sector, factor, or
fundamental link) form a cointegrating relationship: their hedged spread
``s_t = log(P_A,t) - β_t log(P_B,t)`` is stationary, oscillating around a
slow-moving mean. Idiosyncratic shocks push the spread away from its mean;
absent a structural break, it returns.

The classical references are:

  - Engle & Granger (1987), *Cointegration and Error Correction* —
    formalised the residual-stationarity test for cointegration.
  - Gatev, Goetzmann & Rouwenhorst (2006), *Pairs Trading: Performance
    of a Relative-Value Arbitrage Rule* — empirical pairs-rule profitability
    on 1962-2002 US equities (annual alpha ~ 11 %).
  - Avellaneda & Lee (2010), *Statistical Arbitrage in the U.S.
    Equities Market* — Ornstein-Uhlenbeck-calibrated mean-reversion on
    factor-residualised stock returns.

Why this is a complement, not a substitute, to the existing book
----------------------------------------------------------------
Every long-side strategy already in the repository (sma_crossover,
dual_momentum, trend_following, risk_parity, …) is *directionally
exposed* to its underlying market. Even ``bb_reversion`` is long-only.
A long/short pairs strategy on cointegrated US-equity pairs is
mechanically **market-neutral**: its dollar PnL is driven by the
A-βB spread, not by the market level. Daily-return correlation with
any of the directional strategies is expected to be near-zero, so
even a modest stand-alone Sharpe earns its slot via diversification.

Signal construction
-------------------
The strategy operates on a synthetic single-asset "bars" frame whose
``close`` column is the spread *z-score* (computed by the ``PairsEngine``,
which knows about the two legs). This keeps the strategy itself simple
and orthogonal to the dollar-PnL bookkeeping in the engine.

  - ``long_entry_t  = z_{t-1} <= -z_entry``        (spread is "low" → buy spread)
  - ``long_exit_t   = z_{t-1} >=  -z_exit`` or max-hold timeout
  - ``short_entry_t = z_{t-1} >=   z_entry``       (spread is "high" → sell spread)
  - ``short_exit_t  = z_{t-1} <=   z_exit`` or max-hold timeout

The use of ``z_{t-1}`` (one-bar lag) is the same causality discipline as
``trend_following.py`` and ``bb_reversion.py``: today's z-score includes
today's close in the spread, so we must not act on it within the same bar.

Hysteresis
----------
``z_entry > z_exit > 0`` creates a deadband: we *enter* on a strong
deviation (typically ``z_entry = 2.0``) and *exit* once the spread is
much closer to its mean (typically ``z_exit = 0.5``). Without
hysteresis (``z_exit = z_entry``) the strategy whipsaws on the
entry threshold and burns bps on every round trip.

Max-hold guard
--------------
If the spread fails to revert (structural break, regime shift, broken
cointegration), a position can sit losing for months. ``max_hold`` is a
hard time-stop: any position older than ``max_hold`` bars is flushed
regardless of the z-score. ``max_hold = 0`` disables the guard.

Stop-z (cointegration-break stop)
---------------------------------
Pairs trading has one well-known failure mode: the pair *decouples*
(fundamental break, M&A, index reconstitution) and the spread keeps
widening instead of reverting. ``stop_z`` is the second safety net:
if ``|z| >= stop_z`` while in a position pointing the wrong way
(long-pair with z far below -z_entry, or short-pair with z far above
+z_entry), we exit immediately and don't re-enter on the same side
until z normalises back through ``z_exit``. The default ``stop_z = 4.0``
is a 4-sigma extreme — at that point the null hypothesis "pair is
mean-reverting" is statistically rejected, and continuing to hold is
no longer trading the alpha you signed up for. ``stop_z = 0`` disables
it. This is a *design decision*, not a tunable knob — it should not be
optimised on test data.

What is intentionally *not* here
--------------------------------
- **Rolling hedge ratio β.** Computed by the engine, not the strategy.
  The strategy only sees the z-score; β-management belongs to the
  PnL layer because changing β intra-trade is a *rebalance*, not a
  signal.
- **Cointegration test.** ADF/Johansen at entry-time would filter
  weakly-cointegrated pairs. Adding this is a clean follow-up but
  defeats vectorisation; for now we lean on walk-forward OOS
  evaluation to expose broken pairs after-the-fact.
- **Shorting one leg only.** The pair is symmetric: long_pair means
  long A + short β·B, short_pair means short A + long β·B. We do
  not let the strategy take a one-sided position.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class PairsTrading(Strategy):
    """Z-score-driven pairs reversion with hysteresis + max-hold.

    Expects ``bars["close"]`` to be the *z-score* of a pre-computed
    hedged spread (typically produced by ``PairsBacktestEngine``).
    """

    def __init__(
        self,
        z_entry: float = 2.0,
        z_exit: float = 0.5,
        max_hold: int = 30,
        stop_z: float = 4.0,
    ) -> None:
        """
        Args:
            z_entry: |z| threshold to *open* a position. Standard
                values 1.5-2.5. Higher = more selective, fewer
                trades, larger expected reversion per trade.
            z_exit: |z| threshold to *close* a position toward the
                mean. Must satisfy ``0 <= z_exit < z_entry`` to give
                a non-degenerate hysteresis band. ``z_exit = 0``
                exits exactly at the mean; ``z_exit = z_entry`` would
                whipsaw on every threshold crossing.
            max_hold: maximum bars to hold a single position before
                a forced flat-out. ``0`` disables the time-stop.
                Typical 20-60 bars for daily data — sets an upper
                bound on the half-life we are willing to assume.
            stop_z: cointegration-break stop. If |z| reaches ``stop_z``
                while a long-pair (resp. short-pair) is open and the
                spread is moving *against* the trade, exit. Default
                ``4.0`` = 4-sigma extreme; ``0`` disables. See module
                docstring — this is a *design decision*, not a
                tunable parameter, and must satisfy
                ``stop_z > z_entry`` to leave room for normal trades.
        """
        if z_entry <= 0:
            raise ValueError(f"z_entry must be > 0, got {z_entry}")
        if z_exit < 0:
            raise ValueError(f"z_exit must be >= 0, got {z_exit}")
        if z_exit >= z_entry:
            raise ValueError(f"z_exit ({z_exit}) must be < z_entry ({z_entry}) for hysteresis")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if stop_z < 0:
            raise ValueError(f"stop_z must be >= 0, got {stop_z}")
        if stop_z > 0 and stop_z <= z_entry:
            raise ValueError(f"stop_z ({stop_z}) must be > z_entry ({z_entry}) or 0 to disable")
        self.z_entry = float(z_entry)
        self.z_exit = float(z_exit)
        self.max_hold = int(max_hold)
        self.stop_z = float(stop_z)
        self.name = (
            f"pairs_ze{z_entry:g}_zx{z_exit:g}_h{max_hold}_s{stop_z:g}"
            if stop_z > 0
            else f"pairs_ze{z_entry:g}_zx{z_exit:g}_h{max_hold}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        # ``close`` here is the spread z-score, not a price.
        z = bars["close"].astype(float).reset_index(drop=True)
        n = len(z)

        # ---- One-bar causal lag: today's decision uses yesterday's z.
        z_prev = z.shift(1)

        # ---- Pure indicator-based events (before max-hold / stop-z).
        long_entry_ind = (z_prev <= -self.z_entry).fillna(False)
        long_exit_ind = (z_prev >= -self.z_exit).fillna(False)
        short_entry_ind = (z_prev >= self.z_entry).fillna(False)
        short_exit_ind = (z_prev <= self.z_exit).fillna(False)
        # Stop-z fires only when z is moving *against* the position:
        # long-pair (entered at low z) stopped if z falls further to -stop_z.
        # short-pair (entered at high z) stopped if z climbs to +stop_z.
        if self.stop_z > 0:
            long_stop_ind = (z_prev <= -self.stop_z).fillna(False)
            short_stop_ind = (z_prev >= self.stop_z).fillna(False)
        else:
            false_series = pd.Series(False, index=z.index)
            long_stop_ind = false_series
            short_stop_ind = false_series

        # ---- State machine: walk the bars once, tracking position and held bars.
        # Path-dependent because max-hold resets the held-bars clock,
        # and because the entry/exit decisions for time t depend on what
        # the position was at t-1.
        state = np.zeros(n, dtype=np.int8)  # -1, 0, +1
        held = 0
        for t in range(n):
            prev = state[t - 1] if t > 0 else 0
            new = prev
            if prev == 0:
                # Never enter at a stop-z extreme — pair is "broken" right now;
                # wait for it to come back inside the band.
                if long_entry_ind.iat[t] and not long_stop_ind.iat[t]:
                    new = 1
                    held = 1
                elif short_entry_ind.iat[t] and not short_stop_ind.iat[t]:
                    new = -1
                    held = 1
            elif prev == 1:  # currently long the spread
                hit_time = self.max_hold > 0 and held >= self.max_hold
                if long_exit_ind.iat[t] or long_stop_ind.iat[t] or hit_time:
                    new = 0
                    held = 0
                else:
                    held += 1
            else:  # prev == -1, short the spread
                hit_time = self.max_hold > 0 and held >= self.max_hold
                if short_exit_ind.iat[t] or short_stop_ind.iat[t] or hit_time:
                    new = 0
                    held = 0
                else:
                    held += 1
            state[t] = new

        state_s = pd.Series(state, dtype=np.int8)
        prev_state = state_s.shift(1, fill_value=np.int8(0))

        long_entries = (state_s == 1) & (prev_state != 1)
        long_exits = (state_s != 1) & (prev_state == 1)
        short_entries = (state_s == -1) & (prev_state != -1)
        short_exits = (state_s != -1) & (prev_state == -1)

        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
