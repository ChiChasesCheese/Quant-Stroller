"""Engle-Granger cointegration pairs trading.

Economic thesis
---------------
Two assets that share a common economic driver (the EUR and the GBP both
reflect "US dollar strength" against major European currencies; AUD and
NZD both reflect commodity-export economies; KO and PEP both reflect
US consumer-staples demand) tend to move together over the long run
even though each leg individually behaves like a near-random walk. When
the linear combination ``B - beta * A`` is stationary (Engle & Granger
1987; Johansen 1991), the two assets are *cointegrated*: the spread
mean-reverts to a long-run equilibrium even though A and B themselves
do not.

Classic stat-arb (Gatev, Goetzmann & Rouwenhorst 2006, *Pairs Trading:
Performance of a Relative-Value Arbitrage Rule*) trades that spread:

  - Estimate the hedge ratio beta on a rolling window via OLS.
  - Build a z-score of the residual e = B - alpha - beta * A using the
    same window.
  - When z is far from 0, the spread is dislocated; assuming
    cointegration still holds, it will mean-revert. Trade against the
    dislocation:

        z > +entry_z   ->  short the spread  (short B, long beta*A)
        z < -entry_z   ->  long  the spread  (long  B, short beta*A)

  - Exit when |z| < exit_z (mean-reversion complete) or |z| > stop_z
    (cointegration likely broken: get out before the spread runs further).
  - A max-hold time stop catches the corner case where the spread sits
    at moderate z for weeks without resolving.

Why this complements the existing strategies in the repo
--------------------------------------------------------
Every strategy on ``main`` is either single-asset trend / mean-reversion
or long-only multi-asset rotation. None is **dollar-neutral**. A
dollar-neutral pair trade has near-zero directional market exposure by
construction — its PnL comes from spread convergence, not from beta. The
correlation of its equity curve to long-only momentum or to BTC's
mechanical uptrend is structurally near zero, so even a modest stand-
alone Sharpe earns its slot via diversification (criterion 2 of the
acceptance brief).

Implementation details
----------------------
Rolling OLS, closed form, vectorized.
Given a window ``w``, for each ``t`` we fit ``B[s] = alpha_t + beta_t *
A[s]`` over ``s in [t-w, t-1]`` (strictly **prior** bars; the t-th close
is never in its own training window). Closed form on a window:

    beta_t  = Cov_w(A, B) / Var_w(A)
    alpha_t = mean_w(B) - beta_t * mean_w(A)
    resid_t = B_t - (alpha_t + beta_t * A_t)            # residual at t
    z_t     = resid_t / std_w(B - alpha_t - beta_t * A) # standardise

We compute the rolling means / variances / covariances on the raw price
series, then shift each by 1 so the regression coefficient at bar t
only uses information through bar t-1. This is the same causality
discipline ``trend_following.py`` and ``bb_reversion.py`` apply.

We use **log prices** for the regression, not raw prices. The
cointegrating relationship for financial series is overwhelmingly a
multiplicative one: ``log B = alpha + beta * log A + stationary noise``
is the appropriate Engle-Granger setup for prices that grow over time.
Trading on raw prices would silently bias beta toward later-sample
levels.

State machine
-------------
Signals are events (entry/exit thresholds being crossed). We convert
them to a state in ``{-1, 0, +1}`` (-1 = short the spread; 0 = flat;
+1 = long the spread) with a sparse forward-fill, then apply the
max-hold time stop in an O(n) walk. The walk is unavoidable: the time-
since-entry counter is path-dependent.

Position vector
---------------
For state ``s in {-1, 0, +1}`` at bar t with hedge ratio ``beta_t``:

    w_A_t = -s * beta_t / (1 + |beta_t|)       # the hedge leg
    w_B_t =  s * 1      / (1 + |beta_t|)       # the directional leg

Normalising by ``1 + |beta|`` keeps gross exposure at 1 (capital-
constrained, not gross-leverage-constrained). With beta close to 1 (the
canonical FX-vs-FX case) each leg is roughly +/- 0.5. With beta = 2 the
heavier leg gets a third.

What is intentionally *not* here
--------------------------------
- ADF / Johansen statistical tests as part of the trading rule.
  Conventional pairs research re-tests cointegration each rebalance and
  refuses to trade if the p-value rises above some threshold. We
  intentionally do **not** do this: the test introduces an in-sample
  selection bias that's hard to walk-forward correctly, and on rolling
  windows ADF has poor power. Instead, the ``stop_z`` and ``max_hold``
  guards catch broken-cointegration cases at the trading level.
- Cross-sectional pair selection. Choosing *which* pair to trade is a
  separate research problem; this class trades one pre-specified pair.
- Multi-pair portfolio construction. Composing N pair trades into one
  book is a vol-targeting / correlation-aware layer that belongs on
  top of this strategy, not inside it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.pairs_base import PairsStrategy


class CointegrationPairs(PairsStrategy):
    """Engle-Granger style pairs trading on two cointegrated price series."""

    def __init__(
        self,
        lookback: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 60,
        use_log_prices: bool = True,
    ) -> None:
        """
        Args:
            lookback: rolling window for OLS hedge ratio, residual mean &
                std. 60 trading days ≈ 3 months — the canonical Gatev
                window. Smaller windows track regime changes faster but
                are noisier; larger windows smooth out genuine drift.
            entry_z: |z| threshold above which we open a spread position.
                2.0 is the textbook value (Gatev et al. used 2 sigma).
            exit_z: |z| threshold below which we close. Must be smaller
                than ``entry_z``. Tighter exit (e.g. 0.0 = wait for full
                reversion) gives more PnL per trade but lower win rate
                because the spread overshoots both directions.
            stop_z: |z| threshold above which we *also* close — the spread
                blew past the entry without reverting, so cointegration is
                likely broken. ``stop_z = +inf`` disables this guard but
                exposes you to unbounded loss on regime breaks.
            max_hold: maximum bars a position may be held before forced
                exit. ``0`` disables this guard.
            use_log_prices: regress log(B) on log(A) instead of raw prices.
                Almost always what you want for financial series (β
                interpreted as elasticity, not absolute units). Disable
                only for ablation tests.
        """
        if lookback < 5:
            raise ValueError(f"lookback must be >= 5, got {lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}) or there's no hysteresis band"
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}) "
                f"to act as a fail-safe rather than an entry"
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.lookback = int(lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.use_log_prices = bool(use_log_prices)
        self.name = f"coint_pairs_l{lookback}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"

    def _rolling_hedge_and_z(
        self, log_a: pd.Series, log_b: pd.Series
    ) -> tuple[pd.Series, pd.Series]:
        """Return (beta_t, z_t) where both are causal at bar t.

        beta_t = Cov_{[t-w, t-1]}(A, B) / Var_{[t-w, t-1]}(A)
        alpha_t = mean_{[t-w, t-1]}(B) - beta_t * mean_{[t-w, t-1]}(A)
        residual_t = B_t - (alpha_t + beta_t * A_t)
        z_t = residual_t / std_{[t-w, t-1]}(B - beta_t * A)

        The window for the z-score standardiser uses the *same* alpha and
        beta as the current bar -- i.e., it asks "how unusual is this
        residual compared to the distribution of residuals in the recent
        past under this same regression"? This is the standard Gatev
        z-score.
        """
        w = self.lookback
        # All rolling stats are computed on the full series first, then
        # shifted by 1 so today's bar (t) only sees bars [t-w, t-1].
        mean_a = log_a.rolling(w).mean().shift(1)
        mean_b = log_b.rolling(w).mean().shift(1)
        var_a = log_a.rolling(w).var(ddof=0).shift(1)
        cov_ab = log_a.rolling(w).cov(log_b, ddof=0).shift(1)
        # Guard against zero variance (constant A): β undefined → leave as NaN.
        beta = cov_ab / var_a.replace(0, np.nan)
        alpha = mean_b - beta * mean_a

        # Residual at bar t (using the regression fit on bars [t-w, t-1]).
        residual_t = log_b - (alpha + beta * log_a)

        # Std of the residual *within the window*: compute residual at
        # every bar with the current (constant) alpha, beta, then std it.
        # The closed-form is:
        #     var_resid = Var(B) + beta**2 * Var(A) - 2 * beta * Cov(A, B)
        # since alpha only shifts the mean and doesn't affect the variance.
        var_b = log_b.rolling(w).var(ddof=0).shift(1)
        var_resid = var_b + beta * beta * var_a - 2.0 * beta * cov_ab
        # Numerical guard: a perfectly cointegrated pair with var_resid → 0
        # would explode the z-score. Treat as undefined.
        std_resid = np.sqrt(var_resid.clip(lower=0.0)).replace(0, np.nan)

        z = residual_t / std_resid
        return beta, z

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] != 2:
            raise ValueError(
                f"CointegrationPairs requires a 2-column close panel, "
                f"got {close.shape[1]} columns: {list(close.columns)}"
            )

        col_a, col_b = close.columns[0], close.columns[1]
        close = close.astype(float)

        if self.use_log_prices:
            # log requires strictly positive prices. FX, equity prices, and
            # most futures are positive; agricultural spreads aren't, but
            # this strategy isn't aimed at those.
            if (close <= 0).any().any():
                raise ValueError(
                    "use_log_prices=True requires all prices to be > 0; found non-positive values"
                )
            a = np.log(close[col_a])
            b = np.log(close[col_b])
        else:
            a = close[col_a]
            b = close[col_b]

        beta, z = self._rolling_hedge_and_z(a, b)

        # ---- Sparse event series → state machine.
        # We want state in {-1, 0, +1}. Event encoding:
        #   entry_long (state := +1)  : z < -entry_z   (spread is unusually low → it will rise)
        #   entry_short (state := -1) : z > +entry_z   (spread is unusually high → it will fall)
        #   exit (state := 0)         : |z| < exit_z  OR  |z| > stop_z
        # Then ffill the sparse series.
        entry_long = (z < -self.entry_z).fillna(False)
        entry_short = (z > self.entry_z).fillna(False)
        exit_now = ((z.abs() < self.exit_z) | (z.abs() > self.stop_z)).fillna(False)

        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        # Order of precedence at same bar: stop/exit wins over entry. That
        # way a bar where z is exactly at +entry_z but immediately also
        # past stop_z won't flip-flop entries every bar. (Realistically z
        # is continuous so this only matters at the boundary.)
        state_events = state_events.mask(entry_long, 1.0)
        state_events = state_events.mask(entry_short, -1.0)
        state_events = state_events.mask(exit_now, 0.0)
        state_no_timeout = state_events.ffill().fillna(0.0)

        # ---- Max-hold time stop. Path-dependent, O(n) walk.
        if self.max_hold > 0:
            state_arr = state_no_timeout.to_numpy().copy()
            held_bars = 0
            prev_state = 0.0
            for t in range(len(state_arr)):
                s = state_arr[t]
                if s == prev_state and s != 0.0:
                    held_bars += 1
                else:
                    held_bars = 1 if s != 0.0 else 0
                if held_bars > self.max_hold:
                    state_arr[t] = 0.0
                    held_bars = 0
                prev_state = state_arr[t]
            state = pd.Series(state_arr, index=close.index)
        else:
            state = state_no_timeout

        # ---- Convert state + β → per-leg target weights.
        # Dollar-neutral with gross 1: w_A = -s·|β|·sign(β) / (1 + |β|),
        # but sign(β) is the *sign* of the hedge — for cointegrated prices
        # β is almost always > 0. We keep the formula general.
        # For state = +1 (long spread = long B, short β·A) and β > 0:
        #   w_A = -β / (1 + β),  w_B = +1 / (1 + β)
        # For β < 0 (anti-cointegrated; rare for real-economy pairs): both
        # legs end up on the same side; we still allow it because the
        # math is identical.
        beta_filled = beta.fillna(0.0)
        denom = (1.0 + beta_filled.abs()).replace(0, np.nan)
        w_a = (-state * beta_filled / denom).fillna(0.0)
        w_b = (state * 1.0 / denom).fillna(0.0)

        out = pd.DataFrame({col_a: w_a, col_b: w_b}, index=close.index)
        return out
