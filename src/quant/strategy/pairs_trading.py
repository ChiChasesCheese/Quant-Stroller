"""Cointegration-based pairs trading: market-neutral long-short on a two-asset spread.

Economic thesis
---------------
If two assets ``A`` and ``B`` are *cointegrated*, their log-prices share a
stochastic trend, and the residual

    S_t = log(A_t) - β_t * log(B_t)

is stationary (mean-reverting) even when each leg is non-stationary. Whenever
the spread deviates several standard deviations from its rolling mean, the
expected next-step move of the spread is *back toward the mean*. We trade
that: when ``z(S_t) < -entry``, go long the spread (long ``A``, short ``B``
hedged by ``β``); when ``z(S_t) > +entry``, short the spread.

Key references:

  - Engle & Granger (1987), "Co-integration and error correction".
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of a
    Relative-Value Arbitrage Rule" — the original Wall-Street-Journal-style
    backtest documenting ~11% annualized excess return on equity pairs.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis".
  - Avellaneda & Lee (2010) on stat-arb via PCA — modern multi-asset
    generalization; we do the simple two-asset version.

What makes this strategy diversifying
-------------------------------------
Every existing strategy in this repository (12 of them: sma_crossover,
trend_following, cs_momentum, dual_momentum, dual_momentum_v2,
momentum_tilted_rp, topk_momentum_rp, regime, risk_parity, universal_rp,
grid, bb_reversion) is directional — they make or lose money in proportion
to absolute price moves. Pairs trading is structurally market-neutral: the
P&L stream depends on the *relative* movement of the two legs, not on the
direction of either. Daily-return correlation with directional strategies
should be approximately zero by construction. The Sharpe doesn't need to
be heroic in absolute terms; the diversification slot earns its keep at
even modest stand-alone Sharpe.

Signal construction (all causal)
--------------------------------
Inputs: a ``(ts x 2)`` close DataFrame ``P``. Columns are the two assets.

  - Rolling hedge ratio (OLS slope of log A on log B over window ``β_window``):
      β_t  =  Cov(log A, log B) / Var(log B)            over the trailing window
      alpha_t  =  mean(log A) - β_t * mean(log B)        (intercept; not used in z)
  - Spread:
      S_t  =  log A_t - β_t * log B_t
  - Spread z-score (over window ``z_window``):
      z_t  =  (S_t - mean_window(S)) / std_window(S)

  All rolling stats are computed up through bar ``t`` and then **shifted by one
  bar** before they enter the decision logic. The engine adds one further shift
  at execution time, so the realized trade lag is two bars (decide on ``t``,
  signal acts on ``t+1`` from the strategy's perspective, executes at ``t+2``
  in the engine). That is intentional and matches the discipline in
  ``trend_following.py`` and ``bb_reversion.py``.

State machine
-------------
Standard Bollinger-style entry / exit thresholds on the z-score:

    state[t] = +1   if z[t] < -entry_z   (long the spread)
               -1   if z[t] > +entry_z   (short the spread)
                0   if |z[t]| ≤  exit_z    (mean has been reclaimed)
                ffill otherwise

Conflict at a single bar (sign flip on the same bar) is resolved by taking
the new entry — this matches a discretionary trader's "always be on the
right side of the regression". A hard ``max_hold`` time-stop flushes any
position older than ``max_hold`` bars; this guards against a broken
cointegration that drifts indefinitely.

Target weights
--------------
For a gross exposure budget ``gross`` (default 1.0 = 100% gross,
roughly 50% long + 50% short), at each bar we set:

    w_A[t] = +gross / 2        if state = +1   else
             -gross / 2        if state = -1   else
             0                  if state =  0

    w_B[t] = -β_t * (gross / 2) if state = +1   else
             +β_t * (gross / 2) if state = -1   else
             0                   if state =  0

We never let |β| exceed ``beta_cap`` (default 5.0) when sizing the short leg
— pathological β explosions on a broken pair would otherwise dominate gross
risk. The cap is applied on the size only, not on the spread used for
signaling.

What this strategy intentionally omits
--------------------------------------
- A formal cointegration test (Engle-Granger ADF, Johansen) inside the loop.
  The rolling-OLS hedge ratio is robust to mild non-cointegration; pairs
  selection (which pairs to point this strategy at) is a *research-time*
  decision, not a runtime one. The research note documents the selection
  procedure.
- Multi-asset extension via PCA / eigenportfolios. Cleanly orthogonal task;
  worth its own strategy file.
- Position scaling by trailing PnL or by spread volatility. The fixed
  ``gross`` budget keeps the strategy interpretable; the
  ``PortfolioEngine`` does the bookkeeping.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CointegrationPair(PortfolioStrategy):
    """Mean-revert the residual of a rolling log-OLS regression on two assets.

    Weights are long-short (sum ≈ 0) so the ``PortfolioEngine``'s
    "weights sum to ≤ 1.0" guidance refers to *gross* exposure here, not net.
    Negative weights are passed through to ``vbt.Portfolio.from_orders``,
    which interprets them as short positions when ``size_type='targetpercent'``.
    """

    name = "coint_pair"

    def __init__(
        self,
        beta_window: int = 252,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 30,
        gross: float = 1.0,
        beta_cap: float = 5.0,
    ) -> None:
        """
        Args:
            beta_window: rolling window (bars) for the OLS hedge ratio.
                Default ``252`` (~ one trading year) mirrors Gatev / Goetzmann /
                Rouwenhorst (2006), where pairs are selected and the hedge
                ratio is estimated on a 12-month formation period. The
                cointegration relationship is treated as a slow macro
                structure, so a long window is appropriate.
            z_window: rolling window for the spread z-score. Default ``60``
                (~ 3 months) is the classic trading-period length in Gatev:
                the spread oscillates several times per quarter on most FX
                cross-pairs, and a shorter window scales the threshold to
                the recent regime without being whipped by the structural
                drift the longer ``beta_window`` is meant to capture.
            entry_z: enter the spread when |z| exceeds this many stdevs.
                Classic Gatev value is 2.0.
            exit_z: exit the spread when |z| drops below this threshold.
                Must satisfy ``exit_z < entry_z`` so the system has hysteresis.
            max_hold: maximum bars to hold any spread position. ``0`` disables.
                Guards against broken-cointegration drift.
            gross: target gross exposure as a fraction of equity. ``1.0`` means
                ~50% in A and ~50% in B (gross 100%, net ~0).
            beta_cap: clamp |β| to this value when sizing the short leg. The
                spread/signal logic uses the raw β; only the weight scaling
                is capped, so the regression is honest while position size
                stays bounded under β explosions.
        """
        if beta_window < 5:
            raise ValueError(f"beta_window must be >= 5, got {beta_window}")
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for hysteresis")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if gross <= 0:
            raise ValueError(f"gross must be > 0, got {gross}")
        if beta_cap <= 0:
            raise ValueError(f"beta_cap must be > 0, got {beta_cap}")

        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.gross = float(gross)
        self.beta_cap = float(beta_cap)
        self.name = f"coint_b{beta_window}_z{z_window}_e{entry_z:g}_x{exit_z:g}_h{max_hold}"

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _rolling_ols_beta(log_a: pd.Series, log_b: pd.Series, window: int) -> pd.Series:
        """OLS slope β_t of ``log_a`` on ``log_b`` over a trailing ``window``.

        Closed-form rolling regression: β = Cov(a,b) / Var(b). Numerically
        stable as long as Var(b) is bounded away from zero — the caller
        guards small variances downstream by NaN-masking.
        """
        cov = log_a.rolling(window).cov(log_b)
        var = log_b.rolling(window).var(ddof=0)
        # Use ddof=0 to match closed-form OLS; mixing ddof would yield
        # a slightly biased slope at small windows. cov() default is ddof=1
        # — divide-out and re-multiply to keep apples-to-apples.
        cov0 = cov * ((window - 1) / window)
        beta = cov0 / var
        return beta.replace([np.inf, -np.inf], np.nan)

    # -------------------------------------------------------------- main signal

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] != 2:
            raise ValueError(f"CointegrationPair requires exactly 2 columns, got {close.shape[1]}")
        # Order is significant: the first column is asset A (long when state=+1),
        # the second is asset B (short, hedge-ratio-scaled, when state=+1).
        col_a, col_b = close.columns[0], close.columns[1]

        a = close[col_a].astype(float)
        b = close[col_b].astype(float)

        # Log prices. We treat non-positive prices as missing — FX rates and
        # equity closes are positive by construction; a non-positive value
        # is almost certainly a data artifact.
        log_a = np.log(a.where(a > 0))
        log_b = np.log(b.where(b > 0))

        # Rolling hedge ratio (causal: uses windows ending at t, then shifted).
        beta_raw = self._rolling_ols_beta(log_a, log_b, self.beta_window)
        beta = beta_raw.shift(1)

        # Spread S_t = log A_t - β_{t-1} * log B_t. β is already shifted; we
        # use today's prices intentionally — the spread is what we *observe*
        # at end-of-bar t and act on next bar.
        spread = log_a - beta * log_b

        # Z-score over a trailing window; ddof=0 for closed-form consistency.
        spread_mean = spread.rolling(self.z_window).mean().shift(1)
        spread_std = spread.rolling(self.z_window).std(ddof=0).shift(1)
        # Suppress divisions by ~zero spread variance.
        z = (spread - spread_mean) / spread_std.where(spread_std > 1e-12)

        # ---- Event-driven state machine.
        # entry+: z below -entry → long spread (long A, short B).
        # entry-: z above +entry → short spread.
        # exit:   |z| below exit_z → flat.
        # ffill otherwise. Both events impossible same bar (different signs).
        long_entry = (z < -self.entry_z).fillna(False)
        short_entry = (z > self.entry_z).fillna(False)
        exit_event = (z.abs() < self.exit_z).fillna(False)

        # Build sparse state and ffill. We use float ±1/0; NaN = no event.
        state_evt = pd.Series(np.nan, index=close.index, dtype=float)
        # Order: exits first, then long entries, then short entries, so an entry
        # on the same bar as an exit wins (most recent decision). Setting in
        # this order means the last write per bar dominates.
        state_evt = state_evt.mask(exit_event, 0.0)
        state_evt = state_evt.mask(long_entry, 1.0)
        state_evt = state_evt.mask(short_entry, -1.0)
        state = state_evt.ffill().fillna(0.0)

        # ---- Time stop. Path-dependent; one O(n) pass.
        if self.max_hold > 0:
            s = state.to_numpy().copy()
            held = 0
            for t in range(len(s)):
                if s[t] == 0.0:
                    held = 0
                else:
                    held += 1
                    if held > self.max_hold:
                        s[t] = 0.0
                        held = 0
            state = pd.Series(s, index=state.index)

        # ---- Convert state + β into target weights for [A, B].
        # Cap β for sizing only (the signal already used the raw β).
        beta_cap_s = beta.clip(lower=-self.beta_cap, upper=self.beta_cap).fillna(0.0)
        half = self.gross / 2.0
        w_a = state * half
        w_b = -state * beta_cap_s * half

        out = pd.DataFrame({col_a: w_a, col_b: w_b}, index=close.index)
        # Engine accepts NaN-as-0; we still fill explicitly so the contract
        # is unambiguous for human readers.
        return out.fillna(0.0)
