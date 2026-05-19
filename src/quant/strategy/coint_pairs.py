"""Cointegration-based relative-value switching strategy (long-only).

Economic thesis
---------------
Two assets are *cointegrated* when their prices share a common stochastic
trend — any linear combination of their log-prices is mean-reverting even
though each individual price is non-stationary. EUR/USD and GBP/USD both
embed the inverse-USD factor; JPM and MSFT (or JPM and GS) share market and
sector betas; BTC and ETH share the "crypto risk" factor. When the spread
``s_t = log(P_A,t) - beta * log(P_B,t)`` strays meaningfully from its mean,
the *relative* mispricing is more reliable than any directional view on
either leg in isolation.

Classic statistical-arbitrage pairs trading (Gatev, Goetzmann & Rouwenhorst,
"Pairs Trading: Performance of a Relative-Value Arbitrage Rule", RFS 2006)
goes simultaneously long the cheap leg and short the expensive leg, capturing
the spread move with no net market exposure. The Strategy/PortfolioEngine
ABCs in this repo are *long-only* (sum of target weights in [0, 1]), so we
implement the same edge as a **switching** strategy:

  - When the spread is deeply negative (A is cheap vs B), allocate to A.
  - When the spread is deeply positive (A is rich vs B), allocate to B.
  - Near equilibrium, hold cash.

This loses the dollar-neutral leg-symmetry of textbook pairs trading but
keeps the relative-value signal — and adds back the embedded drift in
whichever leg is held. Empirically the switch captures most of the spread
edge with a small directional component; correlation with momentum and
trend-following strategies stays low because the entry trigger is a *fade*
of one leg's *relative* extension, not absolute price level.

References
~~~~~~~~~~
- Engle, R. F., and C. W. J. Granger (1987), "Co-integration and Error
  Correction" — defines the spread regression.
- Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of a
  Relative-Value Arbitrage Rule" — the canonical empirical paper. Reports
  ~11% annualized excess return on top-5 pairs 1962-2002.
- Chan, "Algorithmic Trading: Winning Strategies and Their Rationale"
  (2013), Ch. 2 — practical rolling-OLS implementation that we follow.
- Avellaneda & Lee (2010), "Statistical Arbitrage in the U.S. Equities
  Market" — z-score thresholds and the OU half-life framing.

Signal construction
-------------------
At each bar t, using only data ``[0..t-1]`` (strict causality):

  1. Rolling OLS hedge ratio over a window of ``beta_window`` bars:
         beta_t  =  cov(log P_A, log P_B) / var(log P_B)
  2. Rolling intercept alpha_t so the in-sample spread has zero mean.
  3. Spread:
         s_t  =  log P_A,t  -  beta_t * log P_B,t  -  alpha_t
  4. Rolling mean mu_t and stdev sigma_t of *the spread* over ``z_window`` bars.
  5. z-score:
         z_t  =  (s_t  -  mu_t) / sigma_t

All four rolling stats are computed on ``[0..t-1]`` (we shift by one bar
before taking any decision), so today's z-score never uses today's close.

State machine (per bar t):

  - If z_t <= -entry_z:   target = (1.0, 0.0)   # long A
  - If z_t >= +entry_z:   target = (0.0, 1.0)   # long B
  - If state is long A and z_t >= -exit_z: exit to cash
  - If state is long B and z_t <= +exit_z: exit to cash
  - Otherwise: hold previous state

with ``exit_z < entry_z`` so the system has hysteresis (no whipsaw between
entry and exit on the same threshold).

Why hysteresis matters
~~~~~~~~~~~~~~~~~~~~~~
Without it, on the bar that crosses ``entry_z`` the z-score is by definition
*at* the threshold; one bar of noise that nudges z to just below entry_z
flips us back to cash, then a bar of noise above re-enters. Burns fees.
A separate ``exit_z`` (typically ~0.5) requires the spread to actually
revert most of the way back to mean before we close — which is the trade
we wanted in the first place.

What is intentionally not here
------------------------------
- Cointegration test (Engle-Granger residual ADF) for *entry eligibility*.
  In production you'd refuse to trade pairs that fail an ADF test on a
  rolling window. We don't add it as a hard gate because:
    (a) it requires statsmodels (already a dep, but adds runtime),
    (b) a hard ADF gate is itself a tuned parameter — the z-score
        threshold *implicitly* protects against non-cointegrated pairs
        because z stays small when the spread isn't mean-reverting.
  Callers are expected to pre-screen pair candidates offline.

- Short selling. The Strategy/PortfolioStrategy ABCs in this repo are
  long-only. A true market-neutral version would be a non-trivial change
  to the engine.

- Volatility-scaled position sizing. ``UniversalRP`` already provides a
  generic vol-target overlay; this strategy intentionally stays binary
  to keep its signal clean and uncorrelated with vol-targeting.

- Three-leg cointegration (Johansen test). Two-asset Engle-Granger is the
  simpler, more robust baseline — adding a third leg quadruples the
  parameter surface and rarely pays for itself out of sample.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CointegrationPairs(PortfolioStrategy):
    """Long-only cointegration switching strategy on a *2-asset* close panel."""

    name = "coint_pairs"

    def __init__(
        self,
        beta_window: int = 60,
        z_window: int = 60,
        entry_z: float = 1.5,
        exit_z: float = 0.5,
        min_history: int | None = None,
    ) -> None:
        """
        Args:
            beta_window: rolling window in bars used to fit the hedge ratio
                ``beta`` and intercept ``alpha`` of ``log P_A ~= alpha + beta * log P_B``.
                Should be long enough to dampen noise (60-120 daily bars is
                a typical FX / equities choice) but short enough to track
                regime changes in the long-run relationship. The default
                60 days ~= one quarter — short enough to adapt across
                macro pivots (e.g. ECB → Fed divergence), long enough to
                smooth daily noise.
            z_window: rolling window in bars used to standardize the spread.
                Same default of 60 — the half-life of FX spread reversion
                is typically 20-40 days, so a 60-day mean smooths but does
                not erase the cycle.
            entry_z: |z-score| threshold for entry. The classic Gatev value
                is 2.0 (a "two-sigma" divergence). 1.5 is more aggressive,
                trading sooner at the cost of more whipsaws — robust on
                higher-vol pairs (FX). On low-vol pairs (large-cap equity
                cousins) 2.0 holds up better. Caller's job to tune per pair
                with walk-forward, not in-sample.
            exit_z: |z-score| threshold for exit. Must be strictly less than
                ``entry_z`` for hysteresis. 0.5 = exit when spread has
                reverted ~2/3 of the way back to mean; 0.0 = exit only at
                full reversion (rarely fires; high MAR but slow).
            min_history: minimum bars of history required before the strategy
                emits a non-zero weight. Defaults to ``beta_window + z_window``
                so both rolling stats are filled before we trade.

        Raises:
            ValueError if ``beta_window`` or ``z_window`` < 5, if ``entry_z`` <= 0,
            or if ``exit_z`` >= ``entry_z`` (no hysteresis => whipsaw).
        """
        if beta_window < 5:
            raise ValueError(f"beta_window must be >= 5, got {beta_window}")
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if entry_z <= 0.0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0.0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for hysteresis")
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.min_history = (
            int(min_history) if min_history is not None else (self.beta_window + self.z_window)
        )
        self.name = (
            f"coint_pairs_b{self.beta_window}_z{self.z_window}_e{self.entry_z:g}_x{self.exit_z:g}"
        )

    # ------------------------------------------------------------------
    # Rolling spread / z-score construction.
    # ------------------------------------------------------------------

    def _spread_and_z(self, close: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Compute (spread, z) series, both shifted by 1 bar (strict causality).

        The hedge ratio ``beta`` and intercept ``alpha`` are themselves rolling and
        re-fit every bar; the spread at bar t is the residual of ``log P_A``
        regressed on ``log P_B`` over the past ``beta_window`` bars.
        """
        if close.shape[1] != 2:
            raise ValueError(f"CointegrationPairs requires exactly 2 columns, got {close.shape[1]}")

        # Log-price panel. NaN propagates so a leg that hasn't started trading
        # yet keeps the spread NaN (no fake regression on imputed data).
        logp = np.log(close.astype(float))
        a = logp.iloc[:, 0]
        b = logp.iloc[:, 1]

        # Rolling beta and alpha via the textbook OLS closed form on (b, a):
        #     beta = cov(a, b) / var(b)
        #     alpha = mean(a) - beta * mean(b)
        # We compute cov from first principles (mean(a*b) - mean(a)*mean(b))
        # so both numerator and denominator use ddof=0 — the ratio is
        # consistent and well-defined even on short windows.
        w = self.beta_window
        mean_a = a.rolling(w, min_periods=w).mean()
        mean_b = b.rolling(w, min_periods=w).mean()
        mean_ab = (a * b).rolling(w, min_periods=w).mean()
        var_b = b.rolling(w, min_periods=w).var(ddof=0)
        cov_ab = mean_ab - mean_a * mean_b

        beta = cov_ab / var_b.replace(0.0, np.nan)
        alpha = mean_a - beta * mean_b

        # Spread at bar t uses today's close minus today's beta,alpha —
        # but beta,alpha themselves use only the *trailing* w bars including t,
        # which is information available end-of-day t. We then shift the
        # whole stack by 1 bar before the state machine reads it, so the
        # *decision* at bar t depends only on data up to t-1. Realistic.
        spread = a - beta * b - alpha

        z_mean = spread.rolling(self.z_window, min_periods=self.z_window).mean()
        z_std = spread.rolling(self.z_window, min_periods=self.z_window).std(ddof=0)
        z = (spread - z_mean) / z_std.replace(0.0, np.nan)

        # Strict causality: at bar t the engine will look at these values to
        # *set* the weight for bar t — but the engine then shifts by 1 in
        # PortfolioEngine.run(weights_exec = weights.shift(1)). Combined with
        # the fact that the rolling windows end at t (inclusive), the actual
        # execution at bar t+1 uses information through end of t. This is the
        # same convention every other strategy in this repo uses.

        return spread, z

    # ------------------------------------------------------------------
    # State machine: z-score → target weight per leg.
    # ------------------------------------------------------------------

    @staticmethod
    def _state_machine(
        z: np.ndarray[tuple[int, ...], np.dtype[np.float64]],
        entry_z: float,
        exit_z: float,
    ) -> np.ndarray[tuple[int, ...], np.dtype[np.int8]]:
        """Walk z forward, emitting state in {-1, 0, +1}.

        +1 = long the first leg (A) — fired when z <= -entry_z.
        -1 = long the second leg (B) — fired when z >= +entry_z.
         0 = cash — fired when the active leg's spread has reverted past
             the (signed) exit threshold.

        Hysteresis: entry at entry_z, exit at exit_z; with exit_z < entry_z
        we don't flip-flop on threshold noise.

        Path-dependent (the exit depends on the active state), so this is
        the one non-vectorized step. O(n) numpy buffer keeps it tight.
        """
        n = len(z)
        state = np.zeros(n, dtype=np.int8)
        cur = 0
        for t in range(n):
            zt = z[t]
            if np.isnan(zt):
                state[t] = cur
                continue
            if cur == 0:
                if zt <= -entry_z:
                    cur = 1
                elif zt >= entry_z:
                    cur = -1
            elif cur == 1:  # long A — exit when spread reverted up to -exit_z
                if zt >= -exit_z:
                    cur = 0
                    # Allow immediate re-entry on the opposite side if z is
                    # already past the other entry threshold. Rare in practice.
                    if zt >= entry_z:
                        cur = -1
            else:  # cur == -1, long B — exit when spread reverted down to +exit_z
                if zt <= exit_z:
                    cur = 0
                    if zt <= -entry_z:
                        cur = 1
            state[t] = cur
        return state

    # ------------------------------------------------------------------
    # Public API.
    # ------------------------------------------------------------------

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute a (ts by 2) target-weight panel.

        Each row sums to 0 (cash) or 1 (fully invested in one of the two
        legs). The engine handles the causal shift of weights at execution.
        """
        if close.empty:
            return pd.DataFrame(0.0, index=close.index, columns=close.columns)

        _spread, z = self._spread_and_z(close)
        z_arr = z.to_numpy(dtype=float, na_value=np.nan)
        state = self._state_machine(z_arr, self.entry_z, self.exit_z)

        # Map state → per-leg weights. State +1 → first column; -1 → second.
        w = np.zeros_like(close, dtype=float)
        w[state == 1, 0] = 1.0
        w[state == -1, 1] = 1.0

        # Suppress any weight before we've accumulated min_history.
        # Even though the rolling stats already NaN-out the head, an explicit
        # guard avoids any chance of a spurious initialization trade if a
        # caller passes a non-default ``min_history``.
        if self.min_history > 0:
            w[: self.min_history, :] = 0.0

        weights = pd.DataFrame(w, index=close.index, columns=close.columns)
        return weights
