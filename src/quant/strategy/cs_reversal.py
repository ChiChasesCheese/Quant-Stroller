"""Cross-sectional short-horizon reversal.

Economic thesis
---------------
Across a basket of liquid assets that are subject to similar macro forces,
recent *relative* losers tend to outperform recent *relative* winners over
the next few days. The mechanism is well documented and distinct from
either momentum (which lives at multi-month horizons) or single-asset
mean reversion (which fires only when one series moves outside its own
band):

  - **Order-flow imbalance / liquidity demand.** Days with above-average
    one-sided demand push prices away from fair value; the imbalance
    reverts as patient liquidity providers harvest it. Lo-MacKinlay
    (1990, "When are Contrarian Profits Due to Stock Market
    Overreaction?") show that the cross-sectional component dominates
    the time-series component at sub-week horizons.
  - **Inventory cycles in dealer markets.** Bid-ask bounce in equities
    and dealer-quote drift in spot FX are mechanically mean-reverting
    over 1-5 days; G10 currency crosses inherit this from the
    interbank market microstructure (Burnside-Eichenbaum-Rebelo 2011,
    "Carry Trade and Momentum in Currency Markets"; Menkhoff-Sarno-
    Schmeling-Schrimpf 2012, "Currency Momentum Strategies", document
    momentum at 1-12mo horizons and reversal below one month).
  - **Behavioural overreaction.** De Bondt & Thaler (1985) showed
    "loser" portfolios outperform "winner" portfolios over horizons
    where attention concentrates and then re-disperses. The same
    cohort of traders that drove the move tomorrow rotates onto the
    next theme; flow normalizes; price reverts.
  - **Cross-sectional, not time-series.** The strategy ranks assets
    *against each other* on the same day. This neutralizes a common
    macro shock — if all currencies sold off because of a USD rally,
    the CS rank still points to the worst relative loser. The
    comparable single-asset reversal (e.g. RSI or Bollinger) cannot
    do this: it would fire on every name on the same day.

Why this is a complement, not a substitute, to the existing repo
----------------------------------------------------------------
The repository ships:

  - Cross-sectional momentum (``cs_momentum``): same family of cross-
    sectional ranking, but **opposite sign** at a **different horizon**.
    cs_momentum picks the past 28-day winners; cs_reversal picks the
    past 5-day losers. Their target weights are nearly mechanically
    anti-correlated within the same universe.
  - Time-series trend / dual momentum / topk momentum / momentum-tilted
    risk parity / universal RP: all *procyclical*. They make money in
    persistent trends and bleed during snap-back chop. cs_reversal
    earns its keep precisely when these strategies whipsaw — a few-day
    overshoot followed by a reversion.
  - ``bb_reversion``: also mean-reverting, but **single-asset and
    indicator-driven**. It can fire on a name that has dropped two
    standard deviations on its own; cs_reversal only fires when one
    name has dropped more than its peers. The two strategies overlap
    when a single asset is both the basket's worst performer AND a
    Bollinger breach, but the typical setups are different.

Signal construction
-------------------
For a wide ``close`` panel of shape ``(T, N)``:

  1. Compute the trailing return ``r_t = close.pct_change(lookback)``.
     Strictly causal: ``r_t`` uses ``close[t]`` and ``close[t-lookback]``,
     both observable by end-of-day t.
  2. Optionally normalize by trailing volatility:
     ``vol_t = pct_change().rolling(vol_window).std()``,
     ``score_t = r_t / vol_t``. The vol divisor neutralizes the case
     where one asset is cyclically louder than the others, so its
     "lookback return" sits in the tails simply because of variance,
     not informativeness. With ``vol_scale=False`` the strategy ranks
     on raw return — closer to the original Jegadeesh (1990) reversal.
  3. Eligibility: an asset must have at least ``min_valid_history``
     non-NaN closes (counted causally — strictly observed before t)
     before it can be selected. This suppresses just-listed
     instruments whose first-month behaviour is dominated by IPO /
     listing dynamics.
  4. Cross-sectional rank by ``score_t`` ascending: the **lowest** score
     is rank 1 (the worst recent performer). Tie-break by column order
     for determinism (``method='first'``).
  5. Long-only target: equal-weight the bottom-K ranked losers; weight
     0 on everyone else. Row sum is 1.0 if at least K eligible assets,
     else (eligible_count / K) — partial cash sleeve naturally.

Holding cadence
---------------
Re-rank every bar but only rebalance on bars where
``bar_index % holding_period == 0``. With ``holding_period == 1`` we
re-rank daily; with ``holding_period == 5`` we re-rank Mondays
(approximately). The 5-day default matches the literature sweet spot
(Lo-MacKinlay's "1-week reversal").

Trading-cost reality check
--------------------------
Cross-sectional reversal at the daily horizon turns over heavily:
roughly ``2 / holding_period * bottom_k / N`` of the basket per bar
(empirically ~30% L1 turnover per rebalance for K=2, N=7,
holding_period=5). At realistic FX costs (2 bps round-trip + 1 bps
slippage = ~3 bps per trade), this is ~3-5% drag per year — meaningful
but not fatal. A literature-grade naive cs_reversal at holding_period=1
on stocks burns ~20% per year on costs and is unprofitable; the 5-day
default deliberately tilts toward survivability.

What is intentionally *not* here
--------------------------------
  - **Shorting the winners.** Real implementations are typically
    dollar-neutral (long bottom-K, short top-K). The repository's
    ``PortfolioStrategy`` ABC enforces ``row_sum ≤ 1.0`` long-only;
    extending to short would require touching the engine and the
    risk router. Leaving as long-only narrows the alpha but keeps
    the strategy compatible with every existing engine and broker
    in the repo. The economic thesis still holds — the long leg
    captures roughly half of the cross-sectional spread.
  - **Per-asset stop-loss.** Daily bars don't have intra-bar precision;
    the holding-period exit acts as an implicit time stop. A trailing
    stop would require event-driven backtesting (BTEngine), not the
    target-weight portfolio engine.
  - **Hedge against macro shock.** This is a relative-value strategy,
    and on a USD-quoted FX basket it inherits a small directional USD
    bias because the long basket is sized 1.0 (i.e. the strategy is
    typically 100% invested in some non-USD currencies, so a USD
    rally hurts uniformly across the basket). A real production
    deployment would overlay a USD-index hedge; here we leave it
    explicit and report the residual USD beta in the research note.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CSReversal(PortfolioStrategy):
    """Long the basket's worst-performing K names over a short lookback.

    Args:
        lookback: bars used for the trailing-return ranking. Default 5
            matches the 1-week reversal horizon (Lo-MacKinlay 1990).
            Going below 3 makes the signal heavily microstructure-noise
            bound; above 21 the strategy crosses into momentum territory
            (signs flip in most cross-sections at ~1-3 month horizons).
        bottom_k: how many worst-ranked assets to hold each rebalance.
            Equal-weight inside. Higher K = smoother return stream and
            lower idiosyncratic risk; lower K = stronger conviction and
            higher Sharpe in clean reversal regimes but also higher
            blow-up risk.
        holding_period: bars between rebalances. Defaults to ``lookback``
            so the strategy is approximately self-overlapping (each
            bar is exactly one rebalance cycle's worth of return).
            ``holding_period=1`` re-ranks every bar (high turnover).
        min_valid_history: minimum non-NaN closes required for an asset
            to be eligible. Counts strictly observed history before t.
        vol_scale: divide each asset's lookback return by its trailing
            standard deviation before ranking. Highly recommended on
            heterogeneous baskets (e.g. a mix of CHF and ZAR FX).
            ``False`` reduces the strategy to a raw ranked-return
            reversal — used for ablation only.
        vol_window: trailing standard-deviation window for the vol
            normalizer. Ignored when ``vol_scale=False``.
        assets: optional subset of close columns to consider as the
            ranking universe. Other columns are kept in the output
            with weight 0. ``None`` = use all columns.
    """

    name = "cs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        bottom_k: int = 2,
        holding_period: int | None = None,
        min_valid_history: int = 60,
        vol_scale: bool = True,
        vol_window: int = 60,
        assets: list[str] | None = None,
    ) -> None:
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        if bottom_k < 1:
            raise ValueError(f"bottom_k must be >= 1, got {bottom_k}")
        if min_valid_history < 1:
            raise ValueError(f"min_valid_history must be >= 1, got {min_valid_history}")
        if vol_scale and vol_window < 5:
            raise ValueError(f"vol_window must be >= 5 when vol_scale=True, got {vol_window}")
        hp = lookback if holding_period is None else holding_period
        if hp < 1:
            raise ValueError(f"holding_period must be >= 1, got {hp}")

        self.lookback = int(lookback)
        self.bottom_k = int(bottom_k)
        self.holding_period = int(hp)
        self.min_valid_history = int(min_valid_history)
        self.vol_scale = bool(vol_scale)
        self.vol_window = int(vol_window)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.empty:
            return close.copy().astype(float)

        cols_universe = self.assets if self.assets else list(close.columns)
        cols_universe = [c for c in cols_universe if c in close.columns]
        if not cols_universe:
            return pd.DataFrame(0.0, index=close.index, columns=close.columns)

        close_sub = close[cols_universe].astype(float)

        # ---- Trailing return (causal) ----
        ret = close_sub.pct_change(self.lookback)

        # ---- Optional vol normalization ----
        if self.vol_scale:
            daily = close_sub.pct_change()
            vol = daily.rolling(self.vol_window).std()
            # Avoid division by zero for dead/constant series.
            score = ret / vol.replace(0.0, np.nan)
        else:
            score = ret

        # ---- Eligibility: enough observed history ----
        # ``cumsum`` of non-NaN flags counts observed bars *up to and
        # including* t. We require ``min_valid_history`` strictly
        # before t (causal), so shift by 1.
        observed = close_sub.notna().astype(int).cumsum().shift(1).fillna(0.0)
        eligible = (observed >= self.min_valid_history) & score.notna()

        # ---- Cross-sectional rank: lowest score = rank 1 (worst loser) ----
        score_masked = score.where(eligible, other=np.nan)
        ranks = score_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)
        chosen = (ranks <= self.bottom_k).astype(float)

        # ---- Equal-weight inside the chosen set ----
        # Row sum = chosen.sum(axis=1); when fewer than K eligible, the
        # row sum is < K. We weight by 1/K so the basket is partially
        # invested rather than re-scaling the smaller selection up to
        # full notional. This is more conservative and matches the
        # Antonacci-style "if you can't fill, hold cash" convention
        # used elsewhere in the repo.
        w_sub = chosen / float(self.bottom_k)

        # ---- Reindex back to full close columns (zeros for excluded) ----
        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        w.loc[:, w_sub.columns] = w_sub.to_numpy()

        # ---- Holding-period gating: ffill weights between rebalances ----
        # We rebalance on bars where ``index % holding_period == 0``.
        # Weights at non-rebalance bars carry over from the previous
        # rebalance (drift in *target* weights, not realized weights —
        # the engine will handle realized drift on its own).
        if self.holding_period > 1:
            mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
