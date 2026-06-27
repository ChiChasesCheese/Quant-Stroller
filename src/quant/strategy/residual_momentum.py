"""Residual (idiosyncratic) momentum — Blitz, Huij & Martens (2011).

Economic thesis
---------------
Plain cross-sectional momentum (rank stocks by trailing 12-1 month return, long
the winners) is a robust anomaly, but it has an ugly failure mode: **momentum
crashes**. Because a winner portfolio mechanically loads on whatever factor has
been rising, momentum builds up a large *time-varying* market/beta exposure.
When the market sharply reverses (2009-Q2, 2020-Q2), that embedded beta bet
unwinds violently and momentum gives back years of gains in weeks.

Blitz-Huij-Martens isolate the part of momentum that is *not* a factor bet.
For each stock they regress its returns on the market over a rolling window,
strip out the fitted (beta·market) component, and rank stocks on the momentum
of the **residual** return. The residual is idiosyncratic by construction, so:

  * the long-short book is ~beta-neutral → far smaller momentum-crash tail;
  * the signal has a *higher information ratio* than total-return momentum
    (Blitz et al. report roughly double the IR over 1930-2009);
  * crucially it is **low-correlated** to plain price momentum — it is the
    same anomaly with the toxic factor-timing component removed.

Formulation (daily adaptation of the monthly original)
------------------------------------------------------
1. Daily returns ``r_i`` for every stock and the market proxy ``r_m`` (SPY).
2. **Rolling market-model regression** over ``reg_window`` days::

       r_i,t = alpha_i,t + beta_i,t * r_m,t + eps_i,t

   beta/alpha come from a trailing window ending at t (rolling cov/var — no
   future data). The residual is ``eps = r_i - alpha - beta*r_m``.
3. **Residual momentum signal** at t: standardize the cumulative residual over
   the 12-1 month formation window (skip the most recent ``skip`` days because
   the last month is short-horizon reversal, not momentum)::

       signal_i,t = mean(eps over [t-formation, t-skip]) / std(eps over same)

   Dividing by the residual vol is the Blitz step that turns a raw residual sum
   into an information-ratio-like, cross-sectionally comparable score.
4. Rank cross-sectionally, hold the top fraction equal-weighted (long-only tilt
   that runs on the cash-shared :class:`PortfolioEngine`). The market proxy is
   excluded from the tradeable set. The long-short residual spread (the cleaner
   academic object) is evaluated in ``research/residual_momentum_backtest.py``.

Causality
---------
``beta_t`` uses returns through t, but the formation window only sums residuals
through ``t-skip`` (>=21 days old), and the engine shifts weights one more bar
before filling. Every operation is a backward ``rolling`` — strictly no
look-ahead. ``residual_panel`` is truncation-invariant (see the test suite):
recomputing on ``close.iloc[:T]`` reproduces the head rows exactly.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def residual_panel(
    close: pd.DataFrame,
    market_col: str,
    reg_window: int = 252,
) -> pd.DataFrame:
    """Rolling market-model residual returns for every column except ``market_col``.

    Vectorized rolling OLS via rolling moments: for each asset i,
    ``beta = cov(r_i, r_m) / var(r_m)`` and ``alpha = mean(r_i) - beta*mean(r_m)``
    over the trailing ``reg_window``; ``residual = r_i - alpha - beta*r_m``.

    Returns a DataFrame aligned to ``close`` (market column dropped). Rows with
    insufficient history are NaN. Strictly backward-looking.
    """
    if market_col not in close.columns:
        raise ValueError(f"market_col {market_col!r} not in close columns")
    if reg_window < 20:
        raise ValueError(f"reg_window must be >= 20, got {reg_window}")

    r = close.pct_change()
    r_m = r[market_col]
    assets = [c for c in close.columns if c != market_col]
    r_a = r[assets]

    w = reg_window
    mean_m = r_m.rolling(w).mean()
    var_m = r_m.rolling(w).var(ddof=0)
    mean_a = r_a.rolling(w).mean()
    # E[r_i * r_m] - E[r_i]E[r_m]  (population covariance, matching var ddof=0)
    cross = r_a.mul(r_m, axis=0).rolling(w).mean()
    cov = cross.sub(mean_a.mul(mean_m, axis=0))

    beta = cov.div(var_m.replace(0.0, np.nan), axis=0)
    alpha = mean_a.sub(beta.mul(mean_m, axis=0))
    fitted = alpha.add(beta.mul(r_m, axis=0))
    resid = r_a.sub(fitted)
    return resid


class ResidualMomentum(PortfolioStrategy):
    """Long-only top-fraction residual-momentum tilt (Blitz-Huij-Martens 2011).

    The close panel must contain ``market_col`` (e.g. ``"SPY"``); it is used as
    the market factor and never traded. All other columns form the tradeable
    cross-section.
    """

    name = "residual_momentum"

    def __init__(
        self,
        market_col: str,
        reg_window: int = 252,
        formation: int = 252,
        skip: int = 21,
        top_frac: float = 0.2,
        holding_period: int = 21,
        min_history: int = 300,
    ) -> None:
        """
        Args:
            market_col: column in ``close`` used as the market factor (excluded
                from the tradeable universe).
            reg_window: trailing days for the rolling market-model regression
                (252 ≈ 12 months, the Blitz 36-month original scaled to daily
                while keeping the formation window at 12-1 months).
            formation: total length of the residual-momentum formation window.
            skip: most-recent days excluded from the formation window (1-month
                short-term-reversal skip).
            top_frac: fraction of the eligible cross-section to hold long.
            holding_period: days between rebalances (signal recomputed daily,
                acted on every ``holding_period`` bars to control turnover).
            min_history: minimum valid closes before a name is eligible.
        """
        if not 0.0 < top_frac <= 1.0:
            raise ValueError(f"top_frac must be in (0, 1], got {top_frac}")
        if formation <= skip:
            raise ValueError(f"formation ({formation}) must exceed skip ({skip})")
        if reg_window < 20:
            raise ValueError(f"reg_window must be >= 20, got {reg_window}")
        self.market_col = market_col
        self.reg_window = int(reg_window)
        self.formation = int(formation)
        self.skip = int(skip)
        self.top_frac = float(top_frac)
        self.holding_period = int(holding_period)
        self.min_history = int(min_history)

    def signal(self, close: pd.DataFrame) -> pd.DataFrame:
        """Standardized residual-momentum score per tradeable asset (causal)."""
        resid = residual_panel(close, self.market_col, self.reg_window)
        # Formation window = [t-formation, t-skip]: shift past the reversal month,
        # then take the IR of residuals (mean / std) over the remaining window.
        body = self.formation - self.skip
        skipped = resid.shift(self.skip)
        mu = skipped.rolling(body).mean()
        sd = skipped.rolling(body).std(ddof=0)
        return mu.div(sd.replace(0.0, np.nan))

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        assets = [c for c in close.columns if c != self.market_col]
        score = self.signal(close)

        # Eligibility: enough valid history AND a finite score this bar.
        count = close[assets].notna().astype(int).cumsum()
        eligible = (count >= self.min_history) & score.notna()
        score = score.where(eligible, other=np.nan)

        # Top-fraction of the *eligible* names each bar (>=1).
        n_elig = eligible.sum(axis=1)
        k = np.maximum(1, np.floor(n_elig * self.top_frac).astype(int))
        ranks = score.rank(axis=1, ascending=False, method="first", numeric_only=True)
        chosen = ranks.le(k, axis=0).astype(float)
        chosen = chosen.where(eligible, other=0.0)

        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        if self.holding_period > 1:
            rebalance = np.arange(len(w)) % self.holding_period == 0
            w = w.where(pd.Series(rebalance, index=w.index), other=np.nan).ffill().fillna(0.0)

        # Re-attach the (untraded) market column so the frame matches ``close``.
        out = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        out[assets] = w
        return out
