"""Cointegration-based pair rotation (long-only, multi-pair).

Economic thesis
---------------
Two assets whose log-prices are *cointegrated* share a common stochastic
trend: their linear combination is mean-reverting even when each leg
itself is a random walk. The textbook formulation (Engle & Granger 1987)
is

    log P_A(t) = alpha + beta * log P_B(t) + eps(t),     eps(t) ~ I(0)

A widening of eps beyond its rolling distribution signals a temporary
mispricing of A relative to B. Classical pair-trading shorts the rich
leg and longs the cheap leg so the net market exposure is zero
(Vidyamurthy 2004; Gatev-Goetzmann-Rouwenhorst 2006). For a long-only
portfolio that cannot short — equity wrappers, retirement accounts,
spot-only crypto — the same edge survives in a degraded form: rotate
capital *into* the cheap leg of the pair and out of the rich leg, so
the long allocation tilts toward whichever asset is currently below
its cointegrating equilibrium.

Why this is a complement, not a substitute, to anything already shipping
-----------------------------------------------------------------------
The repo's portfolio strategies all chase *winners*: dual_momentum,
cs_momentum, momentum_tilted_rp, topk_momentum_rp, trend_following.
A pair-rotation strategy mechanically does the opposite within each
pair — it rotates *toward the loser* whenever the spread is dislocated.
Its edge lives in the residual spread, which is by construction the
component of returns orthogonal to the common trend the momentum
strategies are trading. As a result, pair rotation has near-zero
correlation with the existing book and earns its slot via
diversification even at moderate stand-alone Sharpe.

Why this is *also* not the same as bb_reversion
----------------------------------------------
``BBReversion`` is single-asset short-horizon mean reversion against the
asset's own moving average. Cointegration pairs is *cross-asset*: the
mean-reversion anchor is an OTHER asset's price, not a smoothed version
of the asset's own price. The two trade orthogonal phenomena (a
single-stock dip vs. a sector-relative dislocation) and combine well.

Signal construction
-------------------
For each user-specified pair ``(A, B)`` and each bar t, compute:

    1. Rolling OLS slope and intercept of log P_A on log P_B over the
       last ``lookback`` bars (closed-form, vectorised — Cov / Var).
       beta_t  = Cov_w(la, lb) / Var_w(lb)
       alpha_t = mean_w(la) - beta_t * mean_w(lb)
    2. Residual spread:  eps_t = la_t - alpha_t - beta_t * lb_t.
    3. Z-score of ε against its own rolling mean / std over ``z_window``.
    4. Per-pair state machine (long_A / flat / long_B). Entry on |z| >
       ``entry_z`` (z<0 → long A; z>0 → long B). Exit on |z| ≤ ``exit_z``
       OR after ``max_hold`` bars OR when |z| > ``stop_z`` (regime break,
       cut losses; the spread blew further out instead of reverting).
    5. Equal-weight allocation across all pairs in a non-flat state.

Causality
---------
The strategy never shifts data internally — it lets the
``PortfolioEngine`` apply the universal ``shift(1)`` at execution time.
Decisions at end-of-bar t become orders at bar t+1. All rolling stats
use windows ending at t, which is fine: today's close is observable
before today's close. The look-ahead test in the test suite enforces
this by truncation — the strategy's output for bars [0..k] must be
identical regardless of whether the input contains bars [0..k] or
[0..n>k].

Multiple-pairs / overlap accounting
-----------------------------------
Multiple pairs can share an asset (e.g. (EURUSD, GBPUSD) and
(EURUSD, USDCHF)). The contribution of each active pair is 1/N where N
is the count of pairs in non-flat state at bar t; if two pairs both
land long_A, the asset receives 2/N total — natural conviction
weighting. The row sum stays ≤ 1.0 by construction.

Hard regime-break protection
----------------------------
Cointegrating relationships do break (the SNB EUR/CHF de-peg in Jan
2015; the post-Brexit GBP repricing in Jun 2016; ad-hoc spread blow-ups
across 2020 COVID liquidity crisis). The strategy's defence is the
``stop_z`` exit: if the spread keeps moving away from the mean instead
of reverting, exit with a finite loss rather than ride the regime
break to a 30 %+ drawdown. A second line of defence is the
``max_hold`` time stop, which forces an exit after N bars regardless
of mean-reversion progress. Both are standard in production stat-arb.

What this is intentionally *not*
--------------------------------
- A cointegration *test* gating engine (Engle-Granger ADF on the
  residual; Johansen). The OLS β + z-score normalisation already
  handles non-cointegrated series gracefully — z stays in
  N(0, 1) rather than diverging, so the entry threshold is rarely
  triggered. Adding an explicit ADF test would (a) introduce
  statsmodels as a hard dependency for one strategy, (b) mostly
  reduce trade count without improving per-trade expectancy.
- A short-leg implementation. The PortfolioStrategy contract is
  long-only (row sum ∈ [0, 1]). The economic argument above already
  captures most of the spread alpha in a long-only rotation.
- Pair *discovery*. Pairs are user-specified in the constructor. In
  practice you'd select via cross-validated cointegration scoring on
  a training period, then walk-forward. That selection logic
  belongs in a research script, not in the strategy.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy

# Numerical floor for variance of B in the rolling OLS denominator. Below this
# the regression is degenerate (a flat reference asset) and we treat the slope
# as undefined for that bar. ε at the scale of squared log-prices.
_VAR_FLOOR = 1e-12


class CointegrationPairs(PortfolioStrategy):
    """Long-only rotation across cointegrated pairs of a wide close panel.

    Args:
        pairs: list of ``(asset_A, asset_B)`` tuples — both must be column
            labels in the close panel passed to ``target_weights``. Order
            within the tuple matters only for sign of β; both directions
            give identical economic exposure.
        lookback: rolling window for the OLS hedge-ratio estimate.
            Literature default is 60-90 trading days for daily FX
            (Vidyamurthy 2004 ch. 4; Caldeira-Moura 2013).
        z_window: rolling window for the z-score normalisation of the
            residual spread. Often equal to lookback; we keep them
            independent so the user can decouple "estimate the relation"
            from "estimate where the spread is in its own distribution".
        entry_z: |z| threshold to enter a new position. 2.0 = ~95 %
            two-sided confidence under a normal — the historical
            no-edge-without-cost benchmark.
        exit_z: |z| threshold below which we exit. Setting < entry_z
            asymmetrically gives the spread room to fully revert
            (typical: exit at 0.5; some implementations exit at 0).
        stop_z: |z| above which we cut losses. The spread has moved
            *further* away after entry instead of reverting → likely a
            regime break. Must be > entry_z. Setting to a very large
            number disables the stop.
        max_hold: maximum bars per position. 0 disables the time stop.
            Standard cointegration trades close in 5-30 days; setting
            above 60 essentially disables it.

    Raises:
        ValueError on bad parameter values; ValueError when run if any
        pair references a column missing from the close panel.
    """

    name = "cointegration_pairs"

    def __init__(
        self,
        pairs: list[tuple[str, str]],
        lookback: int = 60,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
    ) -> None:
        if not pairs:
            raise ValueError("pairs must be a non-empty list of (A, B) tuples")
        for p in pairs:
            if not (isinstance(p, tuple) and len(p) == 2):
                raise ValueError(f"pairs entry must be a 2-tuple, got {p!r}")
            a, b = p
            if a == b:
                raise ValueError(f"pair {p} has A == B")
        if lookback < 10:
            raise ValueError(f"lookback must be >= 10, got {lookback}")
        if z_window < 10:
            raise ValueError(f"z_window must be >= 10, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for a valid trade band"
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}); "
                "otherwise the entry trigger fires only after the stop"
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")

        self.pairs: list[tuple[str, str]] = [(str(a), str(b)) for a, b in pairs]
        self.lookback = int(lookback)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = (
            f"coint_pairs_{len(self.pairs)}_lb{lookback}_zw{z_window}_e{entry_z:g}_x{exit_z:g}"
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        missing = [c for pair in self.pairs for c in pair if c not in close.columns]
        if missing:
            raise ValueError(
                f"close panel missing columns referenced by pairs: {sorted(set(missing))}"
            )

        n = len(close)
        weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)

        # Per-pair position state on a numpy buffer:
        #   +1 = long A, -1 = long B, 0 = flat. (NB: -1 is *long B*, not short A.)
        per_pair_state = np.zeros((len(self.pairs), n), dtype=np.int8)

        for i, (a, b) in enumerate(self.pairs):
            state = self._pair_state(close[a], close[b])
            per_pair_state[i] = state.to_numpy()

        # Aggregate into target weights. Equal-weight across pairs that are
        # currently in any position; within a pair the full slot goes to the
        # designated long leg.
        for t in range(n):
            active = np.flatnonzero(per_pair_state[:, t] != 0)
            if active.size == 0:
                continue
            slot = 1.0 / active.size
            for i in active:
                a, b = self.pairs[i]
                leg = a if per_pair_state[i, t] == 1 else b
                weights.iat[t, weights.columns.get_loc(leg)] += slot

        return weights

    # ------------------------------------------------------------------
    # Internals — per-pair signal generation
    # ------------------------------------------------------------------

    def _pair_state(self, a: pd.Series, b: pd.Series) -> pd.Series:
        """Return a per-bar state series ∈ {-1, 0, +1} for one pair.

        +1 = long A, -1 = long B, 0 = flat. Strictly causal: each bar's
        state depends only on close prices through that bar.
        """
        # Log-prices. Negative or zero prices (impossible for FX/equity but
        # be defensive) are masked to NaN so the rolling stats skip them.
        la = np.log(a.where(a > 0))
        lb = np.log(b.where(b > 0))

        # Closed-form rolling OLS slope and intercept using rolling means.
        # min_periods = lookback ensures we don't emit a slope from <full window.
        w = self.lookback
        m_la = la.rolling(w, min_periods=w).mean()
        m_lb = lb.rolling(w, min_periods=w).mean()
        m_lalb = (la * lb).rolling(w, min_periods=w).mean()
        m_lb2 = (lb * lb).rolling(w, min_periods=w).mean()
        var_lb = m_lb2 - m_lb * m_lb
        # Floor variance to avoid divide-by-zero spikes in a degenerate
        # window. Values below the floor → β = NaN → spread = NaN → no signal.
        beta = (m_lalb - m_la * m_lb) / var_lb.where(var_lb > _VAR_FLOOR)
        alpha = m_la - beta * m_lb
        spread = la - alpha - beta * lb

        # Z-score via a separate rolling window so users can decouple
        # "what's the relation" from "where in its distribution is the spread".
        zw = self.z_window
        z_mean = spread.rolling(zw, min_periods=zw).mean()
        z_std = spread.rolling(zw, min_periods=zw).std(ddof=0)
        z = (spread - z_mean) / z_std.where(z_std > 0)

        return self._state_machine(z.fillna(0.0).to_numpy())

    def _state_machine(self, z: np.ndarray[tuple[int, ...], np.dtype[np.float64]]) -> pd.Series:
        """Walk a z-score series forward into a {-1, 0, +1} state series.

        State transitions (state at end of bar t determines exposure for t+1
        once the engine applies its shift; this method does *not* shift):

            flat:
              z < -entry_z → +1 (long A; A is below cointegrating value)
              z > +entry_z → -1 (long B; A is above, so B is the cheap leg)
            long A (+1):
              z >= -exit_z OR z <= -stop_z OR held > max_hold → 0 (flat)
            long B (-1):
              z <= +exit_z OR z >= +stop_z OR held > max_hold → 0 (flat)

        Path-dependent: the time-stop counter resets on each flat→long
        transition. Hence the explicit forward sweep — there is no
        vectorised equivalent without an O(n²) dance.
        """
        n = z.size
        state = np.zeros(n, dtype=np.int8)
        cur = 0
        held = 0
        for t in range(n):
            zt = z[t]
            if cur == 0:
                if zt < -self.entry_z:
                    cur, held = 1, 1
                elif zt > self.entry_z:
                    cur, held = -1, 1
            elif cur == 1:
                # Long A. Exit if mean has been (mostly) reclaimed, or stop
                # hit (z went *more* negative — spread blew out further), or
                # we've sat in the position too long.
                held += 1
                if (
                    zt >= -self.exit_z
                    or zt <= -self.stop_z
                    or (self.max_hold > 0 and held > self.max_hold)
                ):
                    cur, held = 0, 0
            else:  # cur == -1
                held += 1
                if (
                    zt <= self.exit_z
                    or zt >= self.stop_z
                    or (self.max_hold > 0 and held > self.max_hold)
                ):
                    cur, held = 0, 0
            state[t] = cur
        return pd.Series(state, dtype=np.int8)
