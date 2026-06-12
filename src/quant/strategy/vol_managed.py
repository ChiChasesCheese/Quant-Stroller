"""Volatility-managed timing (Moreira & Muir 2017, *Journal of Finance*).

Economic thesis
---------------
Realized variance is highly persistent — yesterday's variance is one of the
strongest known predictors of today's variance (Engle 1982 ARCH, Black 1976
leverage effect, Bollerslev 1986). Realized expected return is **not**
proportionally compensating, especially at short horizons: high-vol regimes
do not deliver risk-adjusted-equivalent returns, they typically deliver
worse Sharpe (Moreira & Muir 2017 document this stylized fact across U.S.
equity, twenty-five international indices, ten Fama-French factors, FX, and
Treasury bonds).

Together those two facts imply a near-mechanical rule: scale market exposure
*down* when recent realized variance is high, and *up* when it is low. The
strategy timings only on past variance — there is no view on the direction
of returns. It is the cleanest possible orthogonal sleeve to add to a
momentum / trend / mean-reversion book.

Moreira & Muir 2017 report Sharpe improvements on the U.S. market portfolio
from ~0.45 (buy-and-hold) to ~0.66 (vol-managed) over 1926-2015 with
substantially smaller drawdowns. Independent replications (Cederburg,
O'Doherty, Wang, Yang 2020 *JFE*) confirm the Sharpe improvement is real
in U.S. equity OOS, though smaller than the headline (~+0.1 to +0.2), and
hold up better on drawdown reduction than on raw Sharpe — exactly the
property a diversifying sleeve should have.

What this strategy is NOT
-------------------------
- **Not a market-timing signal on expected returns.** It does not say
  "the market will fall, go to cash". It says "vol is high, take less risk
  per dollar". When vol is low it can be 100 % invested for years.
- **Not a wrapper.** The existing ``regime.apply_vol_target`` rescales the
  weights of an inner strategy. This strategy *is* the timing: there is no
  inner signal to wrap. The composition with other strategies happens at
  the portfolio overlay level, not inside this class.
- **Not a vol-spike crash detector.** The window is meant to capture
  general vol regimes (months), not jump risk (days). Don't shorten the
  window below ~10 trading days unless you want to whipsaw.

Signal construction
-------------------
Daily simple returns r_t = close_t / close_{t-1} - 1.

Realized variance over the past ``vol_window`` returns (excluding the
current bar — strictly causal):

    σ²_{t-1} = Var(r_{t-vol_window}, ..., r_{t-1}) * 252      (annualized)

Target weight at bar t:

    w_t = clip( target_vol² / σ²_{t-1},   0,  max_leverage )

The portfolio engine then shifts ``w`` by one more bar at execution to be
extra-safe against look-ahead. That double-shift is intentional: it matches
how an unmodified weight series would be lagged in a real production
deployment (compute after close of day t, fill at the open / close of t+1).

Default parameters (literature anchors, not tuned in-sample)
------------------------------------------------------------
- ``vol_window = 22``         — Moreira-Muir use 1-month realized variance.
- ``target_vol = 0.15``        — 15 % annualized; a standard CTA / multi-
                                  manager target. The paper uses
                                  variance-matching to buy-and-hold which
                                  is implicit; 15 % is close to long-run
                                  SPY realized vol so the two paths are
                                  comparable.
- ``max_leverage = 1.5``       — Allow scaling above 1.0 in low-vol regimes,
                                  capped so we don't blow up in regime
                                  estimation errors (e.g. data quality
                                  glitch giving sigma -> 0 -> infinite weight).
- ``min_periods``              — Need at least 80 % of the window valid to
                                  compute a weight; before that, weight is
                                  0 (cash). Prevents firing on the first
                                  ten bars of a back-test.

Multi-asset behaviour
---------------------
The class operates on a wide close panel (ts by asset) and computes a
weight *per column independently*: column i is the vol-managed weight for
asset i sized against its own realized variance.

If the panel has K columns and ``cross_sectional_cap=True`` (default), the
row weights are normalized so the row sum is ≤ ``max_leverage`` —
practically this divides each column weight by K, giving K independent
vol-managed sleeves on a cash-shared portfolio. With ``cross_sectional_cap
=False`` each column weight is reported as-is; the user is then expected
to backtest one column at a time (as in the original paper).

Two acceptable patterns:

    # Single-asset use (Moreira-Muir style — pure)
    close = bars_panel[["SPY"]]
    strat = VolManaged(target_vol=0.15, vol_window=22, max_leverage=1.5)
    weights = strat.target_weights(close)

    # Multi-asset use (basket of independent vol-targeted sleeves)
    close = bars_panel[["SPY", "GBPUSD"]]
    strat = VolManaged(target_vol=0.15, vol_window=22,
                       max_leverage=1.0, cross_sectional_cap=True)
    weights = strat.target_weights(close)   # each column ≤ 0.5

Look-ahead audit
----------------
- Returns are computed with ``pct_change`` (uses ``close[t] / close[t-1]``;
  available at the close of bar t — fine, the close of t is what we are
  paid in on bar t).
- Rolling variance is ``shift(1)``-ed so the variance used for the weight
  at bar t uses returns up to bar t-1.
- The PortfolioEngine applies an additional ``shift(1)`` at execution.

So a weight in force during bar t reflects information available *at the
close of bar t-1*, which lines up with the "compute overnight, execute at
next session's close" cycle a practitioner would actually run.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class VolManaged(PortfolioStrategy):
    """Long-only volatility-managed timing: w_t = clip(target_var / RV_{t-1}, 0, Lmax)."""

    name = "vol_managed"

    def __init__(
        self,
        vol_window: int = 22,
        target_vol: float = 0.15,
        max_leverage: float = 1.5,
        periods_per_year: int = 252,
        min_periods_frac: float = 0.8,
        cross_sectional_cap: bool = True,
    ) -> None:
        """
        Args:
            vol_window: rolling window (in bars) used to estimate realized
                variance. 22 ≈ one trading month. Below ~10 the estimator
                is too noisy; above ~60 it lags regime turns.
            target_vol: annualized volatility target as a decimal (0.15 =
                15 %/yr). The weight at bar t scales so realized vol over
                the next bar — if the past vol estimate is accurate — would
                hit this target.
            max_leverage: hard ceiling on the weight per asset. 1.5 means
                up to 50 % notional borrowing in low-vol regimes; set 1.0
                to remain unlevered (long-or-cash only).
            periods_per_year: 252 for U.S. equity / FX calendar; 365 for
                crypto. Used to annualize the variance.
            min_periods_frac: only emit a non-zero weight once at least
                this fraction of ``vol_window`` is filled. Default 0.8
                avoids firing on the first ten bars where the variance
                estimate is unstable.
            cross_sectional_cap: when True (default), divide each column's
                vol-managed weight by the number of valid columns at that
                bar so the row sum is ≤ ``max_leverage``. When False, each
                column's weight is reported as-is — appropriate when the
                user passes a single-asset panel and wants the raw weight.
        """
        if vol_window < 5:
            raise ValueError(f"vol_window must be >= 5, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if max_leverage <= 0:
            raise ValueError(f"max_leverage must be > 0, got {max_leverage}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if not 0 < min_periods_frac <= 1:
            raise ValueError(f"min_periods_frac must be in (0, 1], got {min_periods_frac}")
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.max_leverage = float(max_leverage)
        self.periods_per_year = int(periods_per_year)
        self.min_periods_frac = float(min_periods_frac)
        self.cross_sectional_cap = bool(cross_sectional_cap)
        self.name = f"vol_managed_w{vol_window}_t{target_vol:g}_L{max_leverage:g}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Simple daily returns. ``pct_change`` is fine here — we are not
        # using the result to feed itself, only to compute rolling variance.
        rets = close.pct_change()

        # Annualized realized variance over the past ``vol_window`` bars,
        # excluding the current bar (shift(1)). Use ddof=0 so the estimator
        # matches the population variance formula many practitioners use;
        # the impact vs ddof=1 is < 5 % at vol_window=22.
        min_periods = max(2, int(self.vol_window * self.min_periods_frac))
        realized_var = (
            rets.rolling(self.vol_window, min_periods=min_periods).var(ddof=0)
            * self.periods_per_year
        ).shift(1)

        target_var = self.target_vol * self.target_vol

        # Weight per column. Where variance is NaN (insufficient history) or
        # exactly 0 (constant price — a dead asset) we treat the weight as 0
        # — staying in cash is the safe default.
        weights = target_var / realized_var.where(realized_var > 0)
        weights = weights.clip(lower=0.0, upper=self.max_leverage)
        weights = weights.fillna(0.0)

        if self.cross_sectional_cap and len(close.columns) > 1:
            # Divide by the number of *valid* columns per row so each sleeve
            # contributes 1/K and the row sum stays ≤ max_leverage. A column
            # is "valid" when its realized variance is finite — i.e. it has
            # enough history *and* non-zero close-to-close motion.
            valid = realized_var.notna() & (realized_var > 0)
            n_valid = valid.sum(axis=1).astype(float).replace(0.0, float("nan"))
            weights = weights.div(n_valid, axis=0).fillna(0.0)

        return weights
