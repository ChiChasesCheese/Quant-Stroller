"""Cross-sectional short-horizon reversal — rotate into recent losers.

Economic thesis
---------------
At horizons of a few days to a few weeks, the cross-section of relative
returns inside a fairly homogeneous universe is mean-reverting. Assets
that have *under*-performed their peers tend to bounce back, and assets
that have *over*-performed tend to give back some of the move. The effect
sits in the same family as Lo-MacKinlay (1990) "When are Contrarian
Profits Due to Stock Market Overreaction?", Lehmann (1990) "Fads,
Martingales and Market Efficiency", and Jegadeesh (1990) — short-term
reversal is one of the oldest documented anomalies in equities.

For FX specifically, Burnside, Eichenbaum & Rebelo (2011) and Menkhoff,
Sarno, Schmeling & Schrimpf (2012) document that the **monthly winners**
of G10 currencies revert over the following 1-2 months once the carry
component is netted out, while short-horizon currency reversal (1-3 weeks)
survives even before carry adjustment. The economic story is partial
information diffusion (slow updating of cross-border capital flows) plus
liquidity reabsorption after positioning shocks — the same family of
explanations as equity short-term reversal.

Why this complements what is already in the repo
------------------------------------------------
Existing strategies on the ``PortfolioStrategy`` ABC:

  - ``cs_momentum``      — rank universe by *N-day return*, long **winners**.
  - ``dual_momentum``    — rank universe by 12M return, long winner OR safe asset.
  - ``trend_following``  — Donchian breakout (per-asset state).
  - ``risk_parity``      — inverse-vol weighting, no signal.

All four are *procyclical*. ``CSReversal`` does the mechanical opposite of
``CSMomentum`` on the same statistic (past N-day return): it longs the
**bottom-K** by past return rather than the top-K. Their portfolios over
the same universe are by construction nearly anticorrelated, so it
should diversify a momentum-heavy repo even at a modest stand-alone
Sharpe.

The one existing reversal/contrarian strategy in the repo,
``bb_reversion``, operates on a single asset using indicator bands plus
a long-term trend filter. ``CSReversal`` is multi-asset, ranking-based,
parameter-light. Different alpha mechanism, different code path, very
different correlation profile.

Signal construction
-------------------
At each rebalance bar ``t``:

  1. ``ret_t = close.pct_change(lookback)`` evaluated at bar ``t``.
     This uses ``close[t]`` and ``close[t-lookback]``; the engine's
     ``shift(1)`` then ensures the trade fills at ``t+1``. Strictly causal.
  2. Mask assets with insufficient history (``min_valid_history``) — this
     keeps a just-listed asset (with one or two prints of random noise)
     out of the ranking. NaNs are excluded from the rank by pandas.
  3. Rank rows in *ascending* order (worst return = rank 1).
  4. Take rank ≤ ``bottom_k``. Equal-weight inside that set.
  5. Apply holding-period gating: only recompute weights every
     ``holding_period`` bars; between rebalances, weights are ``ffill``-ed
     so we hold the previous basket. This cuts turnover by ``holding_period``.

The output is a long-only target-weight DataFrame with rows summing
to ``1.0`` whenever at least one asset is eligible; ``0.0`` otherwise
(early-sample warmup, or every asset masked out). Compatible with
``quant.backtest.portfolio_engine.PortfolioEngine`` as-is.

What is intentionally *not* here
--------------------------------
- **Short leg**. A symmetric long-bottom-K, short-top-K dollar-neutral
  variant exists in the literature and produces higher Sharpe, but the
  current ``PortfolioEngine`` is long-only and ``PortfolioStrategy``'s
  documented contract requires row weights in ``[0, 1]``. Adding a
  short leg would be a parallel implementation under a different ABC —
  out of scope for this strategy; see research note.
- **Carry / interest-rate adjustment**. Menkhoff et al. show the bulk of
  the gross-momentum effect on FX is the carry component; subtracting
  the daily interest-rate differential gives a cleaner pure-reversal
  alpha. Implementing it requires a per-currency short-rate panel which
  the current data layer does not ship.
- **Volatility-weighted sizing**. Equal-weight is the literature-default
  baseline; a vol-weighted variant is a natural next iteration but
  introduces a tuned hyperparameter (the vol window).

Regime conditioning (the trend filter)
--------------------------------------
Pure short-term reversal blows up in **trending dollar regimes** because
"buy the worst-performing foreign currencies vs USD" mechanically loads
into the trend (USD-strong-against-everything → keep losing). The same
pathology kills Connors-style equity dip-buying in bear markets and is
why ``BBReversion`` in this repo gates entries on a 200-day SMA.

We apply the same fix cross-sectionally: a per-asset eligibility filter
``close > SMA(trend_window)`` keeps a currency in the ranking pool **only
when that currency is in its own long-term uptrend vs USD**. This turns
the strategy into "rotate into the worst recent dip among currencies
that are otherwise structurally appreciating against the dollar", which
is the cleanly-positive-EV trade per the same priors as Connors-Alvarez.

``trend_window = 200`` is the literature default (Connors-Alvarez 2009;
Faber 2007 "A Quantitative Approach to Tactical Asset Allocation"). It
is **not** tuned. Setting ``trend_window = 0`` disables the filter and
recovers the naive cross-sectional reversal — exposed for ablation only,
not as a running configuration.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CSReversal(PortfolioStrategy):
    """Cross-sectional short-horizon reversal: long the bottom-K of past return."""

    def __init__(
        self,
        lookback: int = 10,
        bottom_k: int = 3,
        holding_period: int = 5,
        min_valid_history: int = 30,
        trend_window: int = 200,
    ) -> None:
        """
        Args:
            lookback: bars used for the ranking return ``close.pct_change(lookback)``.
                FX short-term reversal works in the 5-20 day band; equity
                short-term reversal works in the 5-21 day band. Below 5 days
                the bid-ask bounce eats the signal; above ~30 the effect
                flips sign and becomes momentum (Jegadeesh-Titman).
            bottom_k: number of worst-return assets to hold each rebalance.
                Equal-weight inside the set, so row weight sum is 1.0
                (or 0.0 if no asset clears the trend filter).
            holding_period: bars between rebalances. Daily rebalance burns
                fees; weekly (5) is the literature default for short reversal.
            min_valid_history: bars of valid (non-NaN) close required before
                an asset becomes eligible for ranking.
            trend_window: per-asset SMA-trend filter. An asset is eligible
                only when ``close > SMA(trend_window)`` of itself (Connors-
                Alvarez 2009; same filter used in BBReversion). ``0``
                disables the filter — kept available for ablation but never
                the production setting on real money. ``200`` is the
                literature default and is not a tuned hyperparameter.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if bottom_k < 1:
            raise ValueError(f"bottom_k must be >= 1, got {bottom_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if min_valid_history < 1:
            raise ValueError(f"min_valid_history must be >= 1, got {min_valid_history}")
        if trend_window < 0:
            raise ValueError(f"trend_window must be >= 0, got {trend_window}")
        self.lookback = int(lookback)
        self.bottom_k = int(bottom_k)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)
        self.trend_window = int(trend_window)
        if trend_window > 0:
            self.name = f"cs_reversal_lb{lookback}_k{bottom_k}_h{holding_period}_t{trend_window}"
        else:
            self.name = f"cs_reversal_lb{lookback}_k{bottom_k}_h{holding_period}_NOFILTER"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        ret = close.pct_change(self.lookback)

        # Eligibility: asset must have at least ``min_valid_history`` valid
        # prints ending at or before t, AND the current return must be finite.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ret.notna()

        # Long-term trend filter. ``shift(1)`` on the SMA so today's close
        # is not in the window it is being compared against — same causality
        # discipline as BBReversion / trend_following. An asset is eligible
        # only when it is structurally appreciating vs USD; this guts the
        # USD-bull pathology of naive cross-sectional reversal.
        if self.trend_window > 0:
            sma = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > sma).fillna(False)
            eligible = eligible & in_uptrend

        ret_masked = ret.where(eligible, other=np.nan)

        # Rank ASCENDING: worst-return asset gets rank 1. ``method='first'``
        # breaks ties by column order for run-to-run determinism.
        ranks = ret_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)

        chosen = (ranks <= self.bottom_k).astype(float)

        # Equal-weight inside the chosen set. Row sum = 1 if any asset chosen,
        # else 0 (all rows fully masked → full cash).
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Holding-period gating: keep the basket between rebalances.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
