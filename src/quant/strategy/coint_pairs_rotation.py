"""Cointegration-based pairs rotation: a long-only relative-value strategy.

Economic thesis
---------------
Two assets driven by common macro factors (commodity FX like AUD vs CAD,
European FX like EUR vs GBP, light-sweet crude benchmarks like WTI vs Brent)
tend to share a long-run equilibrium price relationship — they are
*cointegrated*. The relative price (the *spread*) wanders around a moving
mean: idiosyncratic shocks (regional supply, central-bank surprises,
liquidity events) push it away, arbitrageurs and substitution drag it back.

The classic trade is to short the rich leg and long the cheap leg of the
spread (Gatev-Goetzmann-Rouwenhorst 2006, Vidyamurthy 2004,
Avellaneda-Lee 2010). That requires two legs and short capacity.

This strategy is the **long-only adaptation**: at each bar, we hold the
relatively-cheap asset, and rotate into the other when the spread reverses.
The mechanical alpha source — buying the underperformer of a cointegrated
pair — is the same; what we give up is the directional hedge. Whatever the
spread does is what we capture; if both legs rally together we just ride
the cheap one up.

Why this is a complement, not a substitute
------------------------------------------
The repo already ships single-asset mean-reversion (``bb_reversion``),
cross-sectional momentum (``cs_momentum``), absolute / dual momentum,
risk parity baskets, and Donchian trend-following. **None** of them
trade on the *relative* price between a pair. The signal source here
(spread z-score between two pre-selected cointegrated assets) is
mathematically uncorrelated with absolute-price momentum or volatility-
band single-asset reversion, so even modest stand-alone Sharpe earns its
slot via diversification.

Signal construction
-------------------
Given a close panel with exactly two columns ``[A, B]`` (the pair):

1. **Rolling hedge ratio β**.  At bar ``t``, fit OLS on log-prices using
   the previous ``window`` observations *ending at* ``t-1``:

       log(A_τ) = α + β · log(B_τ) + ε_τ      for τ ∈ [t-window, t-1]

   This yields (β_t, α_t) computed from data strictly prior to ``t``.

2. **Spread**.  s_τ = log(A_τ) - α_t - β_t · log(B_τ).
   The spread itself is computed using *current* (α_t, β_t), but the
   z-score statistics μ_t and σ_t come only from the in-window spread,
   which excludes the current bar.

3. **z-score**.  z_t = (s_{t-1} - μ_t) / σ_t.  Crucially we evaluate the
   z-score at the previous observation, never at ``t`` itself — at the
   decision point ``t`` we have already observed close[t-1] (end of
   previous day) but not close[t]; the engine then shifts weights by one
   more bar for execution.

4. **Cointegration filter**.  We only trade when the in-window rolling
   correlation between log(A) and log(B) is at least ``min_corr``.
   Correlation is a fast, robust proxy for cointegration — a rolling
   Engle-Granger ADF test costs O(window) per bar with iterative OLS
   updates and degrades to noise on small windows. A correlation
   threshold catches the same regime ("the pair is still co-moving")
   without the computational overhead, and is what Avellaneda-Lee
   actually use in their production implementation.

5. **Decision rule** (target weights at bar ``t``, before engine shift):

       z < -entry_z and filter passes:  w_A = 1.0, w_B = 0.0
       z > +entry_z and filter passes:  w_A = 0.0, w_B = 1.0
       |z| < exit_z:                    w_A = 0.0, w_B = 0.0  (close out)
       filter fails:                    w_A = 0.0, w_B = 0.0  (force-flat)
       otherwise (hysteresis band):     carry previous weights forward

   The hysteresis band ``exit_z < |z| < entry_z`` prevents whipsaw —
   without it, every bar near ``z = ±entry_z`` would generate a fresh
   rebalance order. With it, we enter on excess (|z| > entry_z), drift
   while the spread is recovering, and only exit when the spread has
   substantially closed (|z| < exit_z).

Why "rotation" rather than "long-cheap, short-rich"
---------------------------------------------------
The engine and the ``PortfolioStrategy`` contract are long-only (weights
in [0, 1]). True pairs trading needs negative weights. We adapt by
rotating: at any given bar we hold exactly *one* leg of the pair (the
cheap one) or *neither* (when the spread is in equilibrium). This
captures most of the spread's mean-reversion edge: when the cheap leg
catches up, we ride it; when the rich leg corrects down, we are out of
it. The directional risk of the underlying common factor remains
un-hedged, which is a real tradeoff disclosed below.

What is intentionally *not* here
--------------------------------
- **Short legs**. Out of scope for ``PortfolioStrategy``'s long-only
  contract. A future ``LongShortPortfolioStrategy`` could add them.
- **Rolling Engle-Granger / Johansen test as the cointegration filter**.
  Correlation is a much cheaper, more robust regime proxy at this
  rebalance frequency. The ADF test on small rolling windows is
  notoriously low-powered (Schwert 1989).
- **Vol scaling** of the position. The pair's spread already has a
  rolling-σ normalisation via the z-score; double-vol-scaling the
  position itself is a portfolio-level concern. Wrap with
  ``apply_vol_target`` from ``regime.py`` if desired.
- **Half-life / time-stop**.  The hysteresis band already prevents
  open positions from drifting indefinitely — if the spread is still
  far from mean, we hold; if it gets close, we exit. A time-stop
  would force-exit otherwise-valid positions.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CointPairsRotation(PortfolioStrategy):
    """Long-only relative-value rotation between two cointegrated assets."""

    def __init__(
        self,
        window: int = 60,
        entry_z: float = 1.5,
        exit_z: float = 0.5,
        min_corr: float = 0.7,
    ) -> None:
        """
        Args:
            window: lookback in bars for rolling β, spread mean/std, and
                cointegration-proxy correlation. Typical values 40-120 for
                daily bars; we default to a ~3-month window.
            entry_z: |z| threshold for opening a position on the cheap leg.
                Lower → more trades, more noise. Connors-style: 1.5-2.0.
            exit_z: |z| threshold below which open positions are flushed.
                Must satisfy ``exit_z < entry_z`` strictly (else the
                hysteresis band collapses and every bar is a rebalance).
            min_corr: minimum in-window correlation between log-prices for
                the cointegration filter to allow trading. 0.7 picks up
                pairs that share macro drivers; 0.5 is more permissive but
                risks trading non-cointegrated pairs.
        """
        if window < 10:
            raise ValueError(f"window must be >= 10, got {window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be strictly less than entry_z ({entry_z})")
        if not -1.0 <= min_corr <= 1.0:
            raise ValueError(f"min_corr must be in [-1, 1], got {min_corr}")
        self.window = int(window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.min_corr = float(min_corr)
        self.name = f"coint_rot_w{window}_e{entry_z:g}_x{exit_z:g}_c{min_corr:g}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] != 2:
            raise ValueError(f"CointPairsRotation requires exactly 2 assets, got {close.shape[1]}")

        # Anchor asset is the first column, paired asset is the second.
        a_col, b_col = close.columns[0], close.columns[1]
        log_a = np.log(close[a_col].astype(float))
        log_b = np.log(close[b_col].astype(float))

        # ---- Rolling OLS β = cov(la, lb) / var(lb), α = mean(la) - β * mean(lb)
        # Using the closed form lets us vectorise: a Python rolling loop calling
        # ``np.polyfit`` would be O(n · window) and dog-slow at n=2000.
        ma = log_a.rolling(self.window, min_periods=self.window).mean()
        mb = log_b.rolling(self.window, min_periods=self.window).mean()
        cov = (log_a * log_b).rolling(self.window, min_periods=self.window).mean() - ma * mb
        var_b = (log_b * log_b).rolling(self.window, min_periods=self.window).mean() - mb * mb

        # β is undefined when log(B) is constant inside the window. Guard with
        # NaN — the filter below will keep us flat on that bar.
        beta = cov / var_b.where(var_b > 1e-12, other=np.nan)
        alpha = ma - beta * mb

        # ---- Causal lag: we decide at end-of-day t-1 with stats computed from
        # the trailing ``window`` bars ending at t-1. Shift everything by 1.
        beta_lag = beta.shift(1)
        alpha_lag = alpha.shift(1)

        # ---- Spread: use the *lagged* β, α applied to the lagged log-prices —
        # all inputs to the trading decision at bar t live at t-1 or earlier.
        log_a_lag = log_a.shift(1)
        log_b_lag = log_b.shift(1)
        spread_lag = log_a_lag - alpha_lag - beta_lag * log_b_lag

        # Spread mean / std over the same window. They are already lagged
        # because spread_lag itself is t-1; rolling stats are causal by
        # construction.
        spread_mean = spread_lag.rolling(self.window, min_periods=self.window).mean()
        spread_std = spread_lag.rolling(self.window, min_periods=self.window).std(ddof=0)
        z = (spread_lag - spread_mean) / spread_std.where(spread_std > 1e-12, other=np.nan)

        # ---- Cointegration proxy: rolling correlation of log-prices over the
        # same window, evaluated on lagged data.
        corr = log_a_lag.rolling(self.window, min_periods=self.window).corr(log_b_lag)
        filter_ok = (corr >= self.min_corr).fillna(False) & z.notna()

        # ---- State machine: discrete weight states with hysteresis.
        # State encoding: -1 → long B (A is rich), 0 → flat, +1 → long A (A is cheap).
        # Transitions:
        #   |z| >= entry_z and filter_ok:  set to sign(-z)
        #     (negative z = spread below mean = A cheap relative to B = long A → +1)
        #     (positive z = spread above mean = A rich → long B → -1)
        #   |z| <= exit_z (any filter):    set to 0
        #   filter_ok is False:            set to 0
        #   otherwise:                     keep prior state
        n = len(close)
        z_arr = z.to_numpy()
        filt_arr = filter_ok.to_numpy()

        state = np.zeros(n, dtype=np.int8)
        prev = 0
        for t in range(n):
            zt = z_arr[t]
            if not filt_arr[t] or np.isnan(zt):
                # No data, or pair is not co-moving: force flat.
                prev = 0
            elif abs(zt) <= self.exit_z:
                prev = 0
            elif abs(zt) >= self.entry_z:
                prev = -1 if zt > 0 else 1
            # else: hysteresis band, hold prior state
            state[t] = prev

        # ---- Translate state to a two-column weights frame.
        w_a = (state == 1).astype(float)
        w_b = (state == -1).astype(float)
        weights = pd.DataFrame(
            {a_col: w_a, b_col: w_b},
            index=close.index,
        )
        return weights
