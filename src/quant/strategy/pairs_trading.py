"""Cointegration-based pairs trading on a synthetic spread series.

Economic thesis
---------------
Two assets are *cointegrated* if a stationary linear combination of their
(log) prices exists, even though each individual series is non-stationary.
Engle-Granger (1987) and Johansen (1988) formalize this. For a cointegrated
pair, the spread

    S_t = log(P_A_t) - β · log(P_B_t)

oscillates around a constant mean. When S_t drifts far from that mean,
arbitrage flows pull it back. Trading the spread — long A / short β·B when
the spread is too low, short A / long β·B when it is too high — earns the
mean-reversion premium without taking outright market direction risk.

References:
  - Gatev, Goetzmann, Rouwenhorst (2006), "Pairs Trading: Performance of a
    Relative-Value Arbitrage Rule", Review of Financial Studies. ~11% annual
    excess return for the Wall-Street-classic 50-pair US-equity portfolio,
    even net of conservative transaction costs.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis".
  - Avellaneda & Lee (2010), "Statistical Arbitrage in the U.S. Equities
    Market". The same idea, applied to a wider universe via PCA.

Why this is a complement, not a duplicate, of the existing strategy roster
-------------------------------------------------------------------------
Every strategy already in the repo (sma_crossover, trend_following,
cs_momentum, dual_momentum*, risk_parity variants, bb_reversion, grid)
takes *directional* bets. They all become correlated whenever the market
trends strongly (procyclical: momentum/trend) or chops (mean reversion).

Pairs trading is *market-neutral*: a long/short position whose payoff
depends only on the *relative* movement of two assets. Its equity-curve
correlation with directional strategies is mechanically near zero —
the entire P&L source is convergence of a spread, not the up/down of
the broader market. This is the textbook argument for the strategy:
diversification, not stand-alone Sharpe.

What this module does and does not do
-------------------------------------
This module implements only the **signal layer**: given a *pre-built spread
bars frame* (computed by ``quant.backtest.pairs_engine.compute_spread``),
it emits long/short entry/exit events based on the z-score of the spread.

The execution layer — converting events into dollar-neutral A/B positions
and computing the equity curve — lives in ``pairs_engine.PairsEngine``.
This split keeps ``PairsTrading`` engine-agnostic and unit-testable in
isolation, mirroring the same separation used by ``BBReversion`` against
``VBTEngine``.

Signal construction
-------------------
Indicators (all rolling, all causal — every rolling output is
``shift(1)``-ed before being compared with today's spread):

  - μ_t = SMA_w(spread)_{t-1}
  - sigma_t = stdev_w(spread)_{t-1}
  - z_t = (spread_t - μ_t) / sigma_t

Trading rules (state-based; the engine handles position carry-over):

  - flat → long_spread:   z_t ≤ -entry_z   (spread is too low; bet on rise)
  - flat → short_spread:  z_t ≥ +entry_z   (spread is too high; bet on fall)
  - long_spread → flat:   z_t ≥ -exit_z    (mean-revert)  or |held| ≥ max_hold
  - short_spread → flat:  z_t ≤ +exit_z    (mean-revert)  or |held| ≥ max_hold

We require ``exit_z < entry_z`` so the entry and exit bands form a deadband:
once inside the entry threshold we hold until close to the centre line.

Why a *time stop* matters
-------------------------
The classic pairs-trading killer is **regime change**: the cointegration
relationship breaks, the spread does not revert, and the position bleeds
until the hedge ratio is re-estimated. ``max_hold`` puts a hard ceiling on
this exposure — after N bars, the position is closed regardless of z.
Setting ``max_hold = 0`` disables this guard (used only for ablation tests).

What is intentionally *not* here
--------------------------------
- Re-estimation of β (that is the engine's job, with a separate window).
- Position sizing by spread volatility. PairsEngine sizes by gross exposure;
  vol-targeting can be layered on top at the portfolio level.
- Stop-losses on a per-leg basis. With daily bars, intra-bar stops are not
  causally observable; the time stop is the strictly-causal proxy.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class PairsTrading(Strategy):
    """z-score-driven spread trader. Emits both long and short events."""

    def __init__(
        self,
        z_window: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 30,
    ) -> None:
        """
        Args:
            z_window: rolling window for the z-score mean and stdev.
            entry_z: enter a position when ``|z| ≥ entry_z``. Must be > 0.
            exit_z: exit when ``|z| ≤ exit_z``. Must satisfy
                ``0 ≤ exit_z < entry_z`` to give a meaningful deadband.
            max_hold: maximum bars to hold a position before forced exit.
                ``0`` disables the time stop. Standard pairs-trading values
                are 20-60 days; we default to ``z_window`` ≈ ``max_hold`` so
                the time stop and the mean estimate share a horizon.
        """
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be strictly less than entry_z ({entry_z})")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_z{z_window}_e{entry_z:g}_x{exit_z:g}_h{max_hold}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        """Compute long/short entry/exit events on a spread bars frame.

        Args:
            bars: spread bars with at least columns ``ts`` and ``close``.
                ``close`` is the spread S_t (typically log(P_A) - β·log(P_B));
                ``ts`` is monotonically increasing UTC. Other OHLCV columns
                are ignored. NaNs in ``close`` (from leading hedge-ratio
                warmup) propagate to NaN z-scores and therefore to False
                signals — no entries fire during warmup.

        Returns:
            Signal with all four event series populated, each aligned to
            ``bars`` and dtype bool.
        """
        spread = bars["close"].astype(float).reset_index(drop=True)
        n = len(spread)

        mu = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        # When the stdev is zero (degenerate window, e.g. a synthetic flat
        # spread in tests), the z-score is undefined → keep it NaN so no
        # signals fire. ``where`` returns NaN where the condition is False.
        sd_safe = sd.where(sd > 0)
        z = (spread - mu) / sd_safe

        long_entry_cond = (z <= -self.entry_z).fillna(False)
        long_exit_cond = (z >= -self.exit_z).fillna(False)
        short_entry_cond = (z >= self.entry_z).fillna(False)
        short_exit_cond = (z <= self.exit_z).fillna(False)

        # State machine: -1 = short spread, 0 = flat, +1 = long spread.
        # The path-dependent time stop forces O(n) iteration.
        state_arr = np.zeros(n, dtype=np.int8)
        held = 0
        cur = 0
        for t in range(n):
            if cur == 1:  # currently long the spread
                if long_exit_cond.iloc[t] or (self.max_hold > 0 and held >= self.max_hold):
                    cur = 0
                    held = 0
                else:
                    held += 1
            elif cur == -1:  # currently short the spread
                if short_exit_cond.iloc[t] or (self.max_hold > 0 and held >= self.max_hold):
                    cur = 0
                    held = 0
                else:
                    held += 1
            else:  # flat — entries are gated by both conditions being mutex
                # If somehow both fire on the same bar (z is simultaneously
                # ≤ -entry and ≥ +entry, impossible since entry_z > 0), we
                # tie-break to long. In practice never happens.
                if long_entry_cond.iloc[t]:
                    cur = 1
                    held = 1
                elif short_entry_cond.iloc[t]:
                    cur = -1
                    held = 1
            state_arr[t] = cur

        state = pd.Series(state_arr, index=spread.index, dtype="int8")
        prev = state.shift(1, fill_value=0).astype("int8")

        long_entries = ((state == 1) & (prev != 1)).astype(bool)
        long_exits = ((prev == 1) & (state != 1)).astype(bool)
        short_entries = ((state == -1) & (prev != -1)).astype(bool)
        short_exits = ((prev == -1) & (state != -1)).astype(bool)

        return Signal(
            long_entries=long_entries.reset_index(drop=True),
            long_exits=long_exits.reset_index(drop=True),
            short_entries=short_entries.reset_index(drop=True),
            short_exits=short_exits.reset_index(drop=True),
        )
