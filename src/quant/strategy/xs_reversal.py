"""Cross-sectional short-horizon reversal with a long-term trend-quality filter.

Economic thesis
---------------
At horizons of one day to one week, equity prices systematically *over-react*
to news flow and liquidity demand. The flip side of the same coin that drives
3-12 month momentum: order-flow imbalances, retail panic, dealer inventory
shocks. These imbalances mean-revert within days as patient liquidity providers
step in. The empirical effect is one of the oldest in cross-sectional asset
pricing.

References:

  - Jegadeesh (1990), "Evidence of Predictable Behavior of Security Returns",
    Journal of Finance. Documented monthly reversal: buying past-month losers
    and selling past-month winners earned ~2%/month in 1934-1987 US stocks.
  - Lehmann (1990), "Fads, Martingales, and Market Efficiency",
    Quarterly Journal of Economics. Same effect at weekly horizon. Gross
    returns ~1.7%/week before costs.
  - Khandani & Lo (2007), "What Happened to the Quants in August 2007?".
    The same long-loser short-winner trade unwound violently when crowded;
    a vivid reminder that this is a liquidity-provision premium, not a free
    lunch — it's compensation for taking the other side of forced sellers.
  - Da, Liu, Schaumburg (2014), "A Closer Look at the Short-Term Return
    Reversal", Management Science. Decomposes reversal into a true
    fundamental-news component (which doesn't pay) and a non-news / liquidity
    component (which does, and survives post-decimalization).

Where the alpha goes wrong without a filter
-------------------------------------------
Naive long-the-loser fails catastrophically when the loser is a structurally
broken stock (think Lehman 2008, Silicon Valley Bank 2023): the dip keeps
dipping. Connors & Alvarez ("Short Term Trading Strategies That Work", 2009)
showed empirically — and Da-Liu-Schaumburg confirmed analytically — that
gating reversal on a long-term-uptrend filter (close > 200-day SMA) keeps
the liquidity-provision premium while discarding the broken-stock losses.
We adopt the same gate.

Why this is a complement to existing momentum strategies
--------------------------------------------------------
The repository ships five cross-sectional momentum strategies (cs_momentum,
dual_momentum, dual_momentum_v2, momentum_tilted_rp, topk_momentum_rp). All
of them buy *winners* over horizons of 1-12 months. This strategy buys
*losers* over a horizon of 3-10 days. The two effects coexist in equity
markets because they live on different time scales and reflect different
microstructure mechanisms — short-horizon liquidity provision vs medium-
horizon information diffusion. They are nearly orthogonal in equity-curve
correlations historically (see ``research/xs_reversal.md`` for the matrix).

Distinct, also, from ``bb_reversion``: that strategy operates on a single
asset's own band breach. This one ranks *across* a basket and only acts on
the most-rejected name(s) — a cross-section bet rather than an absolute bet.

Algorithm
---------
At each rebalance bar:

  1. For every asset, compute the trailing ``lookback`` return
     ``ret_t = close_{t} / close_{t-lookback} - 1``  (default lookback = 5 days).
  2. Compute the long-term trend filter
     ``trend_t = SMA_{trend_window}(close)_{t-1}`` (default 200 days, shifted to
     stay strictly causal).
  3. Eligible set at t: assets where ``close_t > trend_t`` (still in long-term
     uptrend) AND with at least ``min_valid_history`` bars of price data.
  4. Among eligibles, rank by ``ret_t`` *ascending* and take the bottom-``top_k``
     (the worst performers — the ones being faded by the market).
  5. Equal-weight across the chosen set.
  6. Hold the weights for ``holding_period`` bars, then re-rank.
  7. If no eligible assets exist at a rebalance, stay 100% cash.

All windowing functions are strictly backward-looking; the portfolio engine
adds one more ``shift(1)`` at execution so signals computed at end-of-bar t
are filled at bar t+1.

Tunable knobs (and why we set them this way)
--------------------------------------------
- ``lookback=5``  — Lehmann (1990) used 5 trading days; that's the modal
  setting in the literature. Anything shorter (1-2 days) is contaminated
  by bid-ask bounce in microstructure data and is hard to trade cleanly.
  Anything longer (>10 days) starts blending with medium-horizon momentum
  and the sign of the alpha flips.
- ``top_k=2``     — small-K concentrates the bet on the most-rejected names
  where the premium is largest; larger K dilutes by averaging in less-
  extreme rank positions. K should also be much smaller than the universe
  size or rebalance-rate concerns dominate.
- ``holding_period=5`` — half the lookback by Lehmann's logic; if the alpha
  decays within a week, a weekly hold lets the bet pay before the signal
  refreshes. Daily rebalance generates ~5x more trades and is fee-poisoned.
- ``trend_window=200`` — Connors / Faber's 200-DMA. This is so well-known
  it can't reasonably be called a tuned knob. Documented to be relatively
  insensitive in the 150-250 range.
- ``min_valid_history=210`` — must have enough bars to compute the 200-DMA
  itself before the asset becomes eligible.

What is intentionally NOT here
------------------------------
- Short leg. The repo's portfolio engine is long-only. The literature
  reversal premium is roughly symmetric in cross-section, so the long-only
  version captures roughly half the premium — which is still material.
- Vol-weighting within the chosen basket. Equal-weight is a deliberate
  choice: it keeps the strategy's only sizing decision in the K parameter
  and avoids interaction with the volatility regime.
- Time-of-day or intraday execution. Daily bars only; weekly rebalance.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class XSReversal(PortfolioStrategy):
    """Long-only cross-sectional short-horizon reversal with a 200-DMA gate."""

    name = "xs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        top_k: int = 2,
        holding_period: int = 5,
        trend_window: int = 200,
        use_trend_filter: bool = True,
        min_valid_history: int = 210,
    ) -> None:
        """
        Args:
            lookback: trailing window in bars used to compute the cross-sectional
                ranking return. Lehmann (1990) default = 5 daily bars.
            top_k: number of bottom-ranked (worst-performing) assets to hold
                each rebalance. Equal-weighted within the basket.
            holding_period: bars to hold the chosen basket before re-ranking.
                Default 5 ≈ one trading week. A holding_period of 1 with
                ``lookback=5`` is the canonical Lehmann strategy at the cost
                of much higher turnover.
            trend_window: bars in the long-term SMA used as the quality
                filter. Connors / Faber default = 200.
            use_trend_filter: gate eligibility on close > SMA(trend_window).
                When False, the strategy is the naive Jegadeesh / Lehmann
                reversal — exposed for ablation only. Do not run live.
            min_valid_history: minimum number of close observations an asset
                must have before it is eligible for selection. Must be at
                least ``trend_window + 10`` to give the SMA room to warm up.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if min_valid_history < trend_window:
            raise ValueError(
                f"min_valid_history ({min_valid_history}) must be >= "
                f"trend_window ({trend_window}) so the SMA can warm up"
            )
        self.lookback = int(lookback)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.min_valid_history = int(min_valid_history)
        self.name = (
            f"xs_rev_l{lookback}_k{top_k}_h{holding_period}_t{trend_window}"
            if use_trend_filter
            else f"xs_rev_l{lookback}_k{top_k}_h{holding_period}_NOFILTER"
        )

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Trailing-N return per asset. Strictly causal: ret[t] uses close[t]
        # and close[t - lookback]; the portfolio engine adds an extra shift(1)
        # at execution so we trade at t+1.
        ret = close.pct_change(self.lookback)

        # Long-term trend filter, shifted by 1 so today's close is NOT inside
        # its own rolling SMA. Identical discipline to bb_reversion / cs_momentum.
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = close > trend
        else:
            in_uptrend = pd.DataFrame(True, index=close.index, columns=close.columns)

        # Eligibility: enough warm-up history AND in long-term uptrend AND
        # current return is finite. ``cumsum`` of notna counts how many
        # valid bars precede (and include) each row per column.
        history_count = close.notna().astype(int).cumsum()
        eligible = (
            (history_count >= self.min_valid_history) & ret.notna() & in_uptrend.fillna(False)
        )

        # Hide ineligibles before the rank so they cannot be chosen.
        ret_masked = ret.where(eligible, other=np.nan)

        # Rank ascending: the WORST performer gets rank 1, second-worst rank 2.
        # ``method='first'`` makes ties deterministic by column order.
        ranks = ret_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)

        # Bottom-K = ranks 1..top_k.
        chosen = (ranks <= self.top_k).astype(float)

        # Equal-weight inside the chosen basket. Row-sum 0 => 100% cash.
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Hold for ``holding_period`` bars: rebalance every Nth bar, ffill
        # between. The first rebalance is at bar 0; alignment offset is
        # irrelevant since the engine shifts execution anyway.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
