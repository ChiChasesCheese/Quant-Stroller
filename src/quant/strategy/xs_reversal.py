"""Cross-sectional short-horizon residual reversal.

Economic thesis
---------------
Over very short horizons (1-5 trading days), individual stocks tend to
mean-revert their *idiosyncratic* moves. The strategy buys the basket's
recent losers — relative to the basket itself — and waits for the
liquidity-driven overshoot to unwind.

Three established references:

  - Lehmann (1990), "Fads, Martingales, and Market Efficiency". A pure
    contrarian portfolio of weekly losers vs winners earned 1.79% per
    week 1962-1986 (gross). The signal: cumulative *raw* return over a
    short window.
  - Lo-MacKinlay (1990), "When are Contrarian Profits Due to Stock
    Market Overreaction?". Decomposes the 1-week reversal into
    own-autocovariance, cross-autocovariance and a cross-sectional
    component; concludes the bulk is cross-sectional, i.e. *relative*
    underperformance reverts.
  - Da, Liu, Schaumburg (2014), "A Closer Look at the Short-Term Return
    Reversal". Removes systematic factor returns (market, size, value)
    before forming the reversal portfolio. The residual-based version
    survives transaction costs and is robust through the 2000s — the
    raw-return version had been arbitraged away by then.

The economic story: when a stock falls sharply relative to its sector
on a one-week horizon, the move is dominated by *temporary liquidity
demand* (forced sellers — risk parity de-grossing, hedge fund
redemptions, ETF rebalances). Liquidity providers earn a premium for
warehousing that one-sided flow; the premium is recovered as the
imbalance is worked off, typically within days.

Why this complements the existing 12 strategies
-----------------------------------------------
The repository ships:

  - 9 portfolio strategies — cs_momentum, dual_momentum, dual_momentum_v2,
    momentum_tilted_rp, regime, risk_parity, topk_momentum_rp,
    trend_following, universal_rp — all of which either hold a basket
    in proportion to *positive* past returns / vol-budget, or follow a
    Donchian / SMA breakout. **All of them are pro-cyclical.**
  - 2 single-asset trend strategies — sma_crossover and grid (the
    latter sells into strength, but only on a single instrument, and
    has no cross-sectional element).
  - 1 single-asset mean-reversion strategy — bb_reversion (Bollinger
    bands on close vs lower band, with a 200-DMA regime gate).

This strategy is the *cross-sectional counterpart* to bb_reversion and
the *direct opposite* of cs_momentum:

  - cs_momentum:           top-K by  +raw return    over 28 bars
  - **xs_reversal**:       top-K by  -residual ret  over  5 bars

Both run on the same close panel; the sign on the return and the
residualisation are the only structural differences. The two strategies
should be roughly orthogonal in their PnL — cs_momentum makes money in
trending tape, xs_reversal in chop or after sharp single-name shocks.

Signal construction (strictly causal)
-------------------------------------
For a wide close panel ``close`` (rows = bars, cols = assets):

  1. r[t, i] = close[t, i] / close[t-1, i] - 1
  2. m[t]    = mean_i r[t, i]                    (equal-weight basket; the
                                                  "market" proxy when the
                                                  panel is a single sector
                                                  or a sector-balanced set)
  3. e[t, i] = r[t, i] - m[t]                    (idiosyncratic residual)
  4. score[t, i] = - Σ_{s=t-L+1..t} e[s, i]      (negative cum residual;
                                                  lower = recent loser =
                                                  higher score)
  5. eligible[t, i] = (has ``min_valid_history`` valid closes by t)
                     & (r[t, i] is finite)
  6. rank[t, i] over eligibles; chosen = (rank ≤ top_k)
  7. weight = chosen / row_sum(chosen)            (equal-weight long-only)
  8. Re-balance every ``holding_period`` bars; weights persist in
     between via ffill.

The portfolio engine applies ``shift(1)`` before execution, so the
weights computed at end-of-bar t are filled at the close of bar t+1.
No look-ahead.

The market proxy is the cross-sectional mean of the *current* universe
— equivalent to subtracting a basket-of-self return. This is a
deliberate design choice: it makes the strategy self-contained (does
not need a separate index series like SPY) and ensures the residual
literally sums to zero across the universe, so the strategy's signal
is *purely cross-sectional*. If you'd prefer the conventional market-
adjusted residual, swap in an external benchmark series outside this
class.

Why we don't tune ``lookback`` or ``top_k`` in-sample
-----------------------------------------------------
The literature centres are:

  - lookback  = 5  (Lehmann 1990, Da-Liu-Schaumburg 2014)
  - holding   = 5  (weekly)
  - top_k     = 3  out of 10 on small panels; ~decile on large ones.

We expose all three as constructor knobs so the parameter-grid sweep in
``research/xs_reversal_backtest.py`` can demonstrate stability around the
centre, **but** the recommended live config is the literature centre.
Sharpe optimisation across the grid is a robustness check, not a tuning
step.

What is intentionally *not* here
--------------------------------
- Shorting the winners. A long-short version doubles gross exposure and
  triples implementation cost (borrow fees on the short leg + harder
  capacity on the long leg in a cross-sectional setting). The long-only
  truncation captures the larger half of the historical PnL with much
  less operational risk.
- Multi-factor residualisation (market + size + value, as in Da-Liu-
  Schaumburg). Requires fundamental data outside the sandbox; the
  cross-sectional-mean residual is the natural single-asset-class proxy.
- Vol-targeting at the strategy level. The portfolio engine's
  ``cash_sharing=True`` already normalises gross exposure to 1.0.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class XSReversal(PortfolioStrategy):
    """Cross-sectional residual reversal.

    Buys the top-K recent *underperformers vs the basket average* and
    holds for ``holding_period`` bars.
    """

    name = "xs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        top_k: int = 3,
        holding_period: int = 5,
        min_valid_history: int = 30,
        use_residual: bool = True,
        use_trend_filter: bool = True,
        trend_window: int = 200,
        use_basket_trend_filter: bool = True,
    ) -> None:
        """
        Args:
            lookback: window over which to accumulate the residual return
                for ranking. Literature centre is 5 trading days
                (Lehmann; Da-Liu-Schaumburg).
            top_k: number of assets to hold each rebalance. Long-only,
                equal-weighted within the selection.
            holding_period: bars between rebalances. Signal is recomputed
                every bar but only *acted on* at multiples of this. The
                weekly rebalance (5) matches the lookback by convention.
            min_valid_history: minimum days of close history required
                before an asset becomes eligible. Suppresses just-listed
                names whose first weeks have wild moves.
            use_residual: if True, signal = -Σ idiosyncratic return.
                If False, signal = -Σ raw return (Lehmann 1990 baseline).
                The residual version is the post-2000 robust variant;
                the raw version is exposed for ablation only.
            use_trend_filter: if True, an asset is only eligible to be
                bought as a reversal long if its own close is above its
                ``trend_window``-day SMA. This is the canonical Connors
                / Alvarez (2009) refinement, identical to the one
                applied in ``bb_reversion``: dip-buying loses money on
                average *below* the long-term trend (the move you're
                fading is in fact a regime shift, not a temporary
                liquidity demand). Without this filter the long-only
                residual reversal blows up in extended bear regimes
                (2008, 2020 Mar, 2022).
            trend_window: SMA window for the per-asset trend filter.
                200 days is the literature default. Ignored when
                ``use_trend_filter=False``.
            use_basket_trend_filter: if True, the *entire strategy* is
                gated by the universe-mean trend: if the equal-weight
                basket close < its own ``trend_window``-day SMA, every
                weight is forced to 0 (sit in cash). This catches
                broad-based bear markets where the per-asset filter
                still leaves a few names above their 200-DMA and the
                strategy keeps buying dips that compound losses
                (Q1 2020, 2022 H1). It does nothing during single-name
                shocks in an otherwise-healthy market — exactly the
                regime where reversal earns its keep. Independent of
                ``use_trend_filter`` (set True / False / True / True
                combinations are all valid).
        """
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if min_valid_history < 1:
            raise ValueError(f"min_valid_history must be >= 1, got {min_valid_history}")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.lookback = int(lookback)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)
        self.use_residual = bool(use_residual)
        self.use_trend_filter = bool(use_trend_filter)
        self.trend_window = int(trend_window)
        self.use_basket_trend_filter = bool(use_basket_trend_filter)
        suffix = "_resid" if use_residual else "_raw"
        tf = f"_t{trend_window}" if use_trend_filter else "_NOFILTER"
        bt = "_bt" if use_basket_trend_filter else ""
        self.name = f"xs_rev{suffix}_L{lookback}_K{top_k}_H{holding_period}{tf}{bt}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # ---- Per-asset returns. ``pct_change()`` at row t uses close[t]
        # and close[t-1]; both are available by end of bar t. Strictly
        # backward-looking. ``fill_method=None`` keeps NaNs as NaNs so
        # late-listed assets don't synthesize phantom zero returns
        # back-filled from a future first-trade day.
        ret = close.pct_change(fill_method=None)

        # ---- Cross-sectional "market" proxy: equal-weight basket mean.
        # NaN-aware: a return is excluded from the mean if it is NaN
        # (asset not trading yet). This means in early sample the mean
        # is computed from however many assets are listed.
        if self.use_residual:
            mkt = ret.mean(axis=1, skipna=True)
            resid = ret.sub(mkt, axis=0)
        else:
            resid = ret

        # ---- Cumulative residual return over the look-back window.
        # The minus sign converts "loser" into "high score". rolling().sum()
        # at row t aggregates rows t-L+1..t (causal).
        score = -resid.rolling(self.lookback).sum()

        # ---- Eligibility filter.
        # cumsum(notna) at t counts how many valid bars an asset has had
        # through t inclusive. We require at least ``min_valid_history``.
        # Also require the score itself to be finite.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & score.notna()

        # ---- Per-asset trend filter (Connors-Alvarez 2009; same gate
        # as bb_reversion). Long-only mean-reversion bleeds money below
        # the long-term trend because the "deviation" is actually a
        # regime shift, not a temporary mispricing. Restricting entries
        # to above-trend assets recovers the historical edge.
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window, min_periods=self.trend_window).mean()
            above_trend = (close > trend).fillna(False)
            eligible = eligible & above_trend

        # Mask non-eligibles before ranking — they get NaN and are
        # dropped by ``rank``'s numeric_only=True.
        score_masked = score.where(eligible, other=np.nan)

        # ---- Cross-sectional ranking. ascending=False so rank 1 is the
        # highest score (= the largest residual *loss*). ``method='first'``
        # gives a deterministic tie-break by column order, which is what
        # we want for reproducibility.
        ranks = score_masked.rank(axis=1, ascending=False, method="first", numeric_only=True)

        # ---- Top-K selection. If fewer than K eligible at t, we hold
        # whatever is available.
        chosen = (ranks <= self.top_k).astype(float)

        # ---- Equal-weight within the chosen set. If nothing is chosen
        # (e.g. early sample with no eligibles), weights are all zero
        # → 100% cash.
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # ---- Holding-period gating. Rebalance only every ``holding_period``
        # bars; in between, weights carry over via ffill. This mirrors
        # CSMomentum's contract so the two strategies are comparable.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # ---- Basket-level trend filter. Cash override on bear-market
        # bars. We compute the equal-weight basket close from the same
        # universe and apply the same ``trend_window`` SMA. When the
        # basket is below its own trend, every weight is zeroed (the
        # ffill above is already complete, so this is a final overlay).
        # The basket close is built from raw ``close`` (no shift), so at
        # row t it uses information available by end-of-bar t — same
        # causal contract as the per-asset filter.
        if self.use_basket_trend_filter:
            basket = close.mean(axis=1, skipna=True)
            basket_trend = basket.rolling(self.trend_window, min_periods=self.trend_window).mean()
            in_basket_uptrend = (basket > basket_trend).fillna(False)
            w = w.where(in_basket_uptrend, other=0.0)

        return w
