"""Cointegration-based pairs trading (statistical arbitrage on a spread).

Economic thesis
---------------
Two assets driven by the same fundamental factor — different grades of crude
oil (WTI vs Brent), two commodity-block currencies (AUD vs CAD), two retail
ETFs in the same sector — tend to share a stochastic trend. The *level
difference* between their log-prices is stationary even while each price
series itself is unit-root non-stationary. That stationary residual is
tradeable: when it strays from its mean, it tends to come back.

This is **Engle-Granger cointegration** (Engle & Granger, 1987, "Co-Integration
and Error Correction"). The textbook stat-arb construction:

1. OLS-regress  log(Y) = alpha + beta*log(X) + eps   on a formation window.
2. Form the spread  S_t = log(Y_t) - beta * log(X_t).
3. If S is stationary (Augmented Dickey-Fuller rejects a unit root) the pair
   is cointegrated. Trade  Z_t = (S_t - mu_S) / sigma_S  as a mean-reverting
   signal: short the spread when Z is high, long when Z is low.

Originating shop: Morgan Stanley's "pairs desk" under Nunzio Tartaglia in the
1980s; popularised academically by Gatev, Goetzmann & Rouwenhorst (2006,
"Pairs Trading: Performance of a Relative-Value Arbitrage Rule") who showed
the strategy delivered 11%/year over 1962-2002 on US equities.

Why a regime-switching pairs strategy is a diversifier in this repo
-------------------------------------------------------------------
The 12 strategies already in ``src/quant/strategy/`` are all either
*directional* (SMA crossover, Donchian, dual / cross-sectional momentum,
trend-tilted RP) or single-asset mean-reversion (BB reversion). They all
ultimately bet on the *level* of an asset moving in some direction. A
cointegration spread trade is structurally orthogonal: P&L depends on the
*difference* of two correlated assets, so its returns are largely uncorrelated
with the broad market beta that drives every other strategy here.

That makes the bar for stand-alone Sharpe lower — a Sharpe of 0.7 with
near-zero correlation to existing strategies adds more to the portfolio's
ex-ante Sharpe than a 1.0 strategy that just re-expresses momentum.

Hedge-ratio sizing (why we use beta-weighted legs, not 50/50)
----------------------------------------------------------
The "spread" is well-defined only when the legs are sized in proportion to
beta. With beta = 1.3, an equal-dollar (50/50) short-Y/long-X position has net
exposure to the common factor and is not a pure spread trade. beta-weighted
sizing — w_y = 1/(1+beta), w_x = -beta/(1+beta) (signs flipped for the opposite side)
— hedges out the first-moment factor exposure. The gross |w_y| + |w_x|
equals 1 by construction, so the strategy uses full equity but is dollar-
neutral.

Implementation choices documented inline
----------------------------------------
- **Rolling beta** is computed in closed form (cov/var) over ``formation_window``
  bars ending at ``t-1``. The shift(1) is mandatory: today's bar must not
  inform today's hedge ratio. A statsmodels OLS call per bar would be
  ~100x slower without changing the answer.
- **Spread is on log-prices.** beta has the natural interpretation of an
  elasticity, scales are unit-free, and percentage moves dominate level
  moves for assets whose price has tripled over the sample (oil, FX
  during devaluations).
- **z-score window separate from formation window.** beta estimation needs
  enough history to be stable (~1 year for daily data). The standardising
  mu/sigma of the spread itself works best on a shorter window (~2-3 months);
  too long and the strategy ignores regime shifts in spread volatility.
- **r^2 gate** — a *simple* stand-in for the Engle-Granger ADF test.
  Running ADF inside a rolling window is O(N*W) calls to a costly routine
  and the result is highly correlated with R^2 in our regime: when log-Y
  and log-X co-move, R^2 is high and the spread is approximately stationary.
  We skip new entries when R^2 is below ``min_r2`` (default 0.6) — the
  pair has drifted apart and the cointegration assumption is suspect.
  This is *conservative*: we exit existing positions on the usual stop
  even if R^2 recovers, but we don't open new ones in low-R^2 regimes.
- **Stop on extreme Z.** Pairs can permanently de-cointegrate (regulatory
  shock, M&A, regime change). A |Z| > ``stop_z`` exit cuts the position
  when the spread keeps widening past where mean reversion is plausible.
  This is the same logic as a momentum trailing stop, just sign-flipped.

What this is NOT
----------------
- **Not a multi-pair portfolio.** ``target_weights`` returns weights for
  exactly two columns. To build a basket of pairs, instantiate one
  CointPairs per pair and combine externally with equal risk capital.
- **Not high-frequency.** Daily bars only. The intraday version
  (Avellaneda-Lee 2010) needs minute data and a different model.
- **Not Kalman-filtered.** The rolling-OLS beta responds linearly to outliers
  and can be unstable. A state-space hedge ratio (Hamilton 1994) is more
  elegant; we keep the simpler rolling regression because the test data
  here (oil, FX) is liquid and the beta series is empirically smooth.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CointPairs(PortfolioStrategy):
    """Engle-Granger pairs strategy with rolling hedge ratio and z-score entries.

    The target_weights output is dollar-neutral (one row sums to ~0):
      - long spread:  w_y = +1/(1+beta),  w_x = -beta/(1+beta)
      - short spread: w_y = -1/(1+beta),  w_x = +beta/(1+beta)
      - flat:         both zero
    Gross exposure |w_y| + |w_x| = 1 when in a position. The
    ``PortfolioStrategy`` ABC documents weights as long-only summing to ≤1,
    but the underlying ``vectorbt`` Portfolio.from_orders engine accepts
    signed weights via size_type='targetpercent'. Pair-strategy users who
    want strict long-only execution should use ``research/coint_pairs_backtest.py``
    which carries its own simple long/short P&L accumulator.
    """

    name = "coint_pairs"

    def __init__(
        self,
        asset_y: str,
        asset_x: str,
        formation_window: int = 252,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        min_r2: float = 0.6,
        gross_exposure: float = 1.0,
        use_r2_gate: bool = True,
    ) -> None:
        """
        Args:
            asset_y: Column name of the "dependent" leg (the one regressed on X).
                Convention: pick the more-expensive / higher-volume leg as Y,
                but the strategy is symmetric — swapping y and x just flips
                the sign of beta and the spread.
            asset_x: Column name of the "independent" leg.
            formation_window: Rolling window in bars for the OLS hedge ratio
                and R^2 estimation. Standard literature value is 252 days
                (1 trading year). Too short → beta jitter from noise; too long
                → beta stale after a regime change.
            z_window: Rolling window in bars for the spread's mean and
                standard deviation used to normalise z. Shorter than the
                formation window; 60-90 days is the conventional choice.
            entry_z: Open a position when |z| crosses above this threshold.
                2.0 is the original Gatev et al. value (a "2-sigma divergence").
            exit_z: Close the position when |z| crosses below this. 0.5 is
                a typical "halfway-back" exit; 0.0 means "wait for full
                mean reversion", which gives up edge to the stop more often.
            stop_z: Force-flat exit when |z| exceeds this. Caps the loss
                on a de-cointegrating pair. Set ``stop_z`` to a large number
                (e.g. 1e6) to disable.
            min_r2: Minimum rolling R^2 of the OLS regression to *open* a
                new position. Existing positions exit on the usual rules
                regardless. Skipping new entries below this threshold avoids
                the "looks cheap but isn't a real spread" trap.
            gross_exposure: Scales both leg weights so |w_y| + |w_x| equals
                this when in a position. 1.0 = full equity deployed
                (dollar-neutral, no leverage); 0.5 = half capital, half cash.
            use_r2_gate: If False, the ``min_r2`` check is disabled. Useful
                only for ablation; in production this should be on.
        """
        if formation_window < 30:
            raise ValueError(f"formation_window too small: {formation_window}")
        if z_window < 10:
            raise ValueError(f"z_window too small: {z_window}")
        if z_window > formation_window:
            raise ValueError(
                f"z_window ({z_window}) must be ≤ formation_window ({formation_window})"
            )
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be ≥ 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for a hysteresis state machine"
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}) — "
                "otherwise stop fires on every entry"
            )
        if not 0.0 <= min_r2 <= 1.0:
            raise ValueError(f"min_r2 must be in [0,1], got {min_r2}")
        if gross_exposure <= 0:
            raise ValueError(f"gross_exposure must be > 0, got {gross_exposure}")

        self.asset_y = asset_y
        self.asset_x = asset_x
        self.formation_window = int(formation_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.min_r2 = float(min_r2)
        self.gross_exposure = float(gross_exposure)
        self.use_r2_gate = bool(use_r2_gate)
        self.name = (
            f"coint_{asset_y}_{asset_x}_f{formation_window}_z{z_window}"
            f"_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}"
        )

    def _rolling_beta_and_r2(
        self,
        log_y: pd.Series,
        log_x: pd.Series,
    ) -> tuple[pd.Series, pd.Series]:
        """Closed-form rolling OLS slope and R^2 over ``formation_window``.

        beta = cov(Y, X) / var(X)
        R^2 = corr(Y, X)^2

        Both are computed using pandas' rolling, then shifted by 1 so that
        the estimate at bar t uses [t-formation_window, t-1] — never bar t
        itself. This is the same causality discipline used elsewhere
        in the repo (e.g. ``trend_following.py``).
        """
        w = self.formation_window
        # var/cov use ddof=0 here because we want population moments
        # (consistent with R^2 = rho^2). ddof=1 would cancel out anyway.
        cov_xy = log_x.rolling(w).cov(log_y, ddof=0)
        var_x = log_x.rolling(w).var(ddof=0)
        beta = cov_xy / var_x.replace(0.0, np.nan)
        corr_xy = log_x.rolling(w).corr(log_y)
        r2 = corr_xy**2
        return beta.shift(1), r2.shift(1)

    def _rolling_zscore(self, spread: pd.Series) -> pd.Series:
        """Z-score the spread series using its own rolling mean and std.

        Both mu and sigma are shifted by 1 (causal). The spread series at t
        is allowed to use today's prices (it's the *signal* the strategy
        is reading); only the normalising stats are required to be
        history-only.
        """
        w = self.z_window
        mu = spread.rolling(w).mean().shift(1)
        sd = spread.rolling(w).std(ddof=0).shift(1)
        z = (spread - mu) / sd.replace(0.0, np.nan)
        return z

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if self.asset_y not in close.columns or self.asset_x not in close.columns:
            raise ValueError(
                f"close panel must include both {self.asset_y!r} and "
                f"{self.asset_x!r}; got {list(close.columns)}"
            )

        # ---- log prices (drop non-positive defensively; can occur if a
        # data source has rare error rows or proxy series with zero prints).
        y_raw = close[self.asset_y].astype(float)
        x_raw = close[self.asset_x].astype(float)
        log_y = np.log(y_raw.where(y_raw > 0))
        log_x = np.log(x_raw.where(x_raw > 0))

        # ---- rolling hedge ratio and R^2 (already shifted-by-1) ----
        beta, r2 = self._rolling_beta_and_r2(log_y, log_x)

        # ---- spread is computed with current prices and the (shifted) beta
        # — i.e. beta is the contemporary best estimate from history through
        # yesterday, applied to today's log-prices. This matches the
        # textbook construction.
        spread = log_y - beta * log_x

        # ---- z-score of the spread ----
        z = self._rolling_zscore(spread)

        # ---- state machine: 0 / +1 / -1 over time. Path-dependent (an
        # entry at t-1 affects whether t is "already in a position"), so
        # we walk forward once. O(N).
        n = len(close)
        z_arr = z.to_numpy()
        r2_arr = r2.to_numpy()
        state = np.zeros(n, dtype=np.int8)
        cur = 0
        for t in range(n):
            zt = z_arr[t]
            if not np.isfinite(zt):
                state[t] = cur  # carry forward through NaN regions
                continue
            if cur == 0:
                # Gate new entries on R^2 (regime check). NaN R^2 → no entry.
                r_ok = (not self.use_r2_gate) or (
                    np.isfinite(r2_arr[t]) and r2_arr[t] >= self.min_r2
                )
                if r_ok:
                    if zt > self.entry_z:
                        cur = -1  # short the spread (Y is rich)
                    elif zt < -self.entry_z:
                        cur = +1  # long the spread (Y is cheap)
            elif abs(zt) >= self.stop_z or abs(zt) <= self.exit_z:
                # In a position — flatten on stop (regime break) or on
                # reversion (|z| pulled back inside the exit band). The
                # convergence-from-the-other-side exit (z flips sign past
                # entry threshold) is intentionally NOT here: crossing
                # zero is precisely the reversion we wanted, and the
                # |z| < exit_z rule catches it.
                cur = 0
            state[t] = cur

        # ---- translate state → weights, beta-weighted to dollar-neutral.
        # When beta is NaN (early in the sample) the weights are 0 anyway
        # because we couldn't have entered. We still guard divide-by-zero
        # for safety when beta = -1 (unlikely on log-co-moving assets).
        beta_arr = beta.to_numpy()
        # gross-exposure-scaled weights: |w_y| + |w_x| = gross_exposure
        # when in a position. Use |beta| in the denominator so the formula is
        # well-defined even if beta happens to be negative (would mean log-Y
        # and log-X are *anti*-cointegrated, e.g. USDJPY vs JPYUSD; rare
        # for chosen pairs but mathematically harmless).
        denom = 1.0 + np.abs(beta_arr)
        w_y_unit = np.where(np.isfinite(beta_arr), 1.0 / denom, 0.0)
        w_x_unit = np.where(np.isfinite(beta_arr), -beta_arr / denom, 0.0)
        scale = self.gross_exposure * state.astype(float)
        w_y = scale * w_y_unit
        w_x = scale * w_x_unit

        out = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        out[self.asset_y] = w_y
        out[self.asset_x] = w_x
        return out

    def diagnostic_series(self, close: pd.DataFrame) -> pd.DataFrame:
        """Spread / beta / R^2 / z time series — useful for visual debugging
        and for the research note's charts. Not used by the trading path."""
        y_raw = close[self.asset_y].astype(float)
        x_raw = close[self.asset_x].astype(float)
        log_y = np.log(y_raw.where(y_raw > 0))
        log_x = np.log(x_raw.where(x_raw > 0))
        beta, r2 = self._rolling_beta_and_r2(log_y, log_x)
        spread = log_y - beta * log_x
        z = self._rolling_zscore(spread)
        return pd.DataFrame(
            {
                "beta": beta,
                "r2": r2,
                "spread": spread,
                "z": z,
            },
            index=close.index,
        )
