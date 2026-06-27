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

The whole thesis needs **cross-sectional breadth** — enough names that the
idiosyncratic ranking has dispersion to exploit. This implementation is built
for the point-in-time S&P 500 panel (~400 members/day, delistings included),
not a handful of mega-cap survivors.

Market proxy
------------
The factor regressed out is the **cross-sectional equal-weight return of the
panel itself** (``equal_weight_market_return``): at each bar, the mean daily
return across every name that is a valid index member that day. This is
self-contained (no external SPY series needed), automatically point-in-time
(only live members contribute), and is the natural "market" for a panel whose
membership changes through time.

Formulation (daily adaptation of the monthly original)
------------------------------------------------------
1. Daily returns ``r_i`` for every stock and the equal-weight market ``r_m``.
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
   that runs on the cash-shared :class:`PortfolioEngine`). The long-short
   residual spread (the cleaner academic object) is evaluated in
   ``research/residual_momentum_pit.py``.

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


def equal_weight_market_return(close: pd.DataFrame) -> pd.Series:
    """Cross-sectional equal-weight daily return of the panel (the market proxy).

    At each bar, the simple mean of one-day returns across every name with a
    valid (non-NaN) price that day. Point-in-time by construction: names masked
    out (not index members) contribute nothing. Strictly backward-looking — a
    one-day ``pct_change`` whose value at t uses ``close[t]`` and ``close[t-1]``.
    """
    # fill_method=None: never pad-fill across a membership gap (a masked non-member
    # cell must not produce a stale cross-gap return).
    return close.pct_change(fill_method=None).mean(axis=1, skipna=True)


def residual_panel(
    close: pd.DataFrame,
    market_ret: pd.Series | None = None,
    reg_window: int = 252,
    min_periods: int | None = None,
) -> pd.DataFrame:
    """Rolling market-model residual returns for every column of ``close``.

    Vectorized rolling OLS via rolling moments: for each asset i,
    ``beta = cov(r_i, r_m) / var(r_m)`` and ``alpha = mean(r_i) - beta*mean(r_m)``
    over the trailing ``reg_window``; ``residual = r_i - alpha - beta*r_m``.

    Args:
        close: wide (ts x asset) close panel (may carry NaNs for non-members).
        market_ret: the market factor return aligned to ``close.index``. When
            ``None`` the panel's own equal-weight cross-sectional return is used.
        reg_window: trailing days for the regression (252 ≈ 12 months).
        min_periods: minimum valid observations in a window before a beta is
            emitted (defaults to ``reg_window`` — full window). Relaxing it lets
            names with short gaps keep a signal; still strictly causal.

    Returns a DataFrame aligned to ``close``. Rows with insufficient history are
    NaN. Strictly backward-looking.
    """
    if reg_window < 20:
        raise ValueError(f"reg_window must be >= 20, got {reg_window}")
    mp = reg_window if min_periods is None else int(min_periods)

    r = close.pct_change(fill_method=None)
    r_m = equal_weight_market_return(close) if market_ret is None else market_ret
    r_m = r_m.reindex(close.index)

    w = reg_window
    mean_m = r_m.rolling(w, min_periods=mp).mean()
    var_m = r_m.rolling(w, min_periods=mp).var(ddof=0)
    mean_a = r.rolling(w, min_periods=mp).mean()
    # E[r_i * r_m] - E[r_i]E[r_m]  (population covariance, matching var ddof=0)
    cross = r.mul(r_m, axis=0).rolling(w, min_periods=mp).mean()
    cov = cross.sub(mean_a.mul(mean_m, axis=0))

    beta = cov.div(var_m.replace(0.0, np.nan), axis=0)
    alpha = mean_a.sub(beta.mul(mean_m, axis=0))
    fitted = alpha.add(beta.mul(r_m, axis=0))
    resid = r.sub(fitted)
    return resid


class ResidualMomentum(PortfolioStrategy):
    """Long-only top-fraction residual-momentum tilt (Blitz-Huij-Martens 2011).

    Self-contained: the market factor is the panel's own equal-weight
    cross-sectional return, so every column of ``close`` is tradeable. Built for
    a broad point-in-time cross-section (S&P 500 membership panel).
    """

    name = "residual_momentum"

    def __init__(
        self,
        reg_window: int = 252,
        formation: int = 252,
        skip: int = 21,
        top_frac: float = 0.2,
        holding_period: int = 21,
        min_history: int = 300,
    ) -> None:
        """
        Args:
            reg_window: trailing days for the rolling market-model regression
                (252 ≈ 12 months).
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
        self.reg_window = int(reg_window)
        self.formation = int(formation)
        self.skip = int(skip)
        self.top_frac = float(top_frac)
        self.holding_period = int(holding_period)
        self.min_history = int(min_history)

    def signal(self, close: pd.DataFrame) -> pd.DataFrame:
        """Standardized residual-momentum score per asset (causal)."""
        # Relax the regression min_periods so names with short membership gaps
        # (re-entries) still earn a beta; the formation window does the same.
        resid = residual_panel(
            close, reg_window=self.reg_window, min_periods=max(20, self.reg_window // 2)
        )
        # Formation window = [t-formation, t-skip]: shift past the reversal month,
        # then take the IR of residuals (mean / std) over the remaining window.
        body = self.formation - self.skip
        skipped = resid.shift(self.skip)
        mp = max(20, body // 2)
        mu = skipped.rolling(body, min_periods=mp).mean()
        sd = skipped.rolling(body, min_periods=mp).std(ddof=0)
        return mu.div(sd.replace(0.0, np.nan))

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        score = self.signal(close)

        # Eligibility: enough valid history AND a finite score this bar AND a
        # tradeable (non-NaN) price this bar (a masked-out / exited name is flat).
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_history) & score.notna() & close.notna()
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

        # PIT liquidation: a name that leaves the index mid-holding-period (price
        # masked to NaN) must be dropped to cash immediately, not carried flat by
        # the ffill above to the next rebalance.
        w = w.where(close.notna(), other=0.0)

        return w
