"""Cross-sectional short-term reversal on a multi-asset basket.

Economic thesis
---------------
At short horizons (3-10 trading days), assets that have lagged their
cross-sectional peers tend to "catch up" while leaders pull back. The
canonical references are:

  - Jegadeesh (1990) "Evidence of Predictable Behavior of Security Returns"
    documents 1-month reversal in US stock returns.
  - Lehmann (1990) "Fads, Martingales, and Market Efficiency" -- weekly
    reversal across NYSE/AMEX, distinct from the 3-12 month momentum effect
    of Jegadeesh-Titman (1993).
  - Lo & MacKinlay (1990) "When are Contrarian Profits Due to Stock Market
    Overreaction?" -- decomposes reversal profits and shows a large component
    is the **cross-sectional** dispersion of mean returns, not auto-
    correlation. Their lead-lag effect implies a relative-reversal trade
    even when the basket as a whole has zero mean reversal.
  - Menkhoff-Sarno-Schmeling-Schrimpf (2012) "Currency Momentum Strategies"
    examines G10 FX and finds short-horizon (1-week) reversal is robust,
    while 6-12 month momentum coexists at longer horizons.

The mechanism is liquidity provision: a brief order-flow imbalance pushes
one cross-section member away from its peers; market makers absorb the
imbalance over the next several days and the relative price reverts.
Cross-sectional design is critical — it removes the basket-level drift
(which is essentially noise at short horizons) and isolates the
relative-reversal signal.

Why this is a complement, not a substitute, to existing strategies
------------------------------------------------------------------
The repo's existing factors are all *procyclical* — they buy what has
been winning at multi-week-to-multi-month horizons:

  - cs_momentum / topk_momentum_rp / momentum_tilted_rp: long top-K winners
  - dual_momentum / dual_momentum_v2: long winner if it beats safe asset
  - trend_following: Donchian breakout
  - sma_crossover: trend continuation

The only counter-trend strategy is `bb_reversion`, which is single-asset
Bollinger reversion conditioned on a long-term trend. This strategy fills
two distinct gaps:

  1. Cross-sectional (multi-asset, relative) rather than single-asset
     (absolute) mean reversion. Different mechanism, different signal.
  2. Short-horizon (3-10 day) rather than the 1-2 week Bollinger window.
     The two operate at different frequencies and on different signals.

Signal construction
-------------------
For a wide close panel ``C[t, i]`` (rows: timestamps, columns: assets):

  - r_i[t] = log(C[t, i] / C[t - L, i])               # past-L log return
  - z_i[t] = ( r_i[t] - mean_j r_j[t] ) / std_j r_j[t]  # cross-sectional z
  - rank_i[t] = argsort(z_i[t]) across i               # 1 = most negative
  - selected_i[t] = (rank_i[t] <= K)                    # bottom-K losers

All inputs at bar t use only data through bar t — the engine then
``shift(1)``-s weights at execution, so we trade at t+1 close. The
strategy does not need to know about the engine's shift; it only needs
to be backward-looking by construction. ``pct_change(L)`` and
``rolling(L)`` satisfy this.

Sizing inside the selected set
------------------------------
Two modes (controlled by ``weighting``):

  - ``"equal"``: 1/K within the selected set.
  - ``"inverse_vol"``: w_i proportional to 1 / sigma_i, where sigma_i is
    each asset's realized vol over ``vol_window`` bars. Down-weights the
    most volatile pair, which in FX usually means EM tails (BRL, ZAR) --
    protective when those are eligible. Within G10 the dispersion is mild,
    so equal-weight is close to inverse-vol but avoids a parameter.

The selected weights are renormalized to sum to ``target_gross`` (<= 1.0,
default 1.0 = fully invested in the selected set). Non-selected assets
receive zero weight; unselected basket members effectively become cash.

Rebalance gating
----------------
At ``holding_period > 1`` the strategy holds its previous weights between
rebalance bars. This is the standard Jegadeesh-Titman ``L/H/K`` framework
where weights only update every H bars. Daily rebalance is the floor.

Eligibility
-----------
An asset is eligible at bar t iff its rolling return at t is finite and
its prior history is ≥ ``min_valid_history`` bars. This guards against
just-listed pairs (NaN returns) being ranked against established ones.

Edge cases
----------
- ``< K`` eligible assets at t: hold all eligible, still ``target_gross`` total.
- 0 eligible: full cash (row sums to 0).
- Constant prices (zero realized vol): cross-sectional std = 0 → all
  z-scores NaN → no selection → cash. The strategy degenerates gracefully.

What this strategy is intentionally NOT
---------------------------------------
- A long-short factor. Long-only by design to comply with the
  ``PortfolioStrategy`` ABC contract (row sums ≤ 1.0). A long-short
  variant would short the top-ranked basket members; that requires
  leverage support and is left to a future extension.
- An optimal-execution framework. Daily rebalance with target-percent
  orders; slippage is captured via the engine's ``fees_bps`` parameter.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class XSReversal(PortfolioStrategy):
    """Cross-sectional short-term reversal: long bottom-K losers."""

    name = "xs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        top_k: int = 3,
        holding_period: int = 5,
        vol_window: int = 20,
        weighting: str = "inverse_vol",
        min_valid_history: int = 30,
        target_gross: float = 1.0,
    ) -> None:
        """
        Args:
            lookback: bars used to compute the per-asset return that is
                cross-sectionally ranked. Typical short-horizon range:
                3-10 bars.
            top_k: number of bottom-ranked (most-negative cross-sectional
                z-score) assets to hold.
            holding_period: bars between rebalances. Daily = 1.
            vol_window: bars for realized-vol estimation used by
                ``weighting='inverse_vol'``. Ignored for equal-weighting.
            weighting: ``"equal"`` (1/K) or ``"inverse_vol"`` (proportional
                to 1/sigma_i).
            min_valid_history: bars of valid close history required before
                an asset becomes eligible. Suppresses just-listed pairs.
            target_gross: fraction of equity allocated to the selected
                set in total (0 < x <= 1.0). Remainder is cash.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if weighting not in {"equal", "inverse_vol"}:
            raise ValueError(f"weighting must be 'equal' or 'inverse_vol', got {weighting!r}")
        if not 0 < target_gross <= 1.0:
            raise ValueError(f"target_gross must be in (0, 1], got {target_gross}")
        self.lookback = int(lookback)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.vol_window = int(vol_window)
        self.weighting = weighting
        self.min_valid_history = int(min_valid_history)
        self.target_gross = float(target_gross)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.empty:
            return close.copy()

        # ------------------------------------------------------------------
        # 1. Per-asset L-bar log-return. Log-returns make the cross-section
        #    additive and dampen the influence of one outlier mega-move.
        # ------------------------------------------------------------------
        # ``pct_change(L)`` is strictly backward-looking (uses close[t] and
        # close[t-L]); the engine's downstream shift(1) makes execution
        # happen at t+1. Use log for cross-sectional symmetry.
        ret = np.log(close).diff(self.lookback)

        # ------------------------------------------------------------------
        # 2. Cross-sectional z-score per bar.
        #    z_i[t] = (r_i[t] - mu_t) / sigma_t, computed across the i-axis
        #    at the same t. NaN-tolerant.
        # ------------------------------------------------------------------
        mu = ret.mean(axis=1)
        sigma = ret.std(axis=1, ddof=0)
        # When the cross-section has zero dispersion (sigma=0) or fewer than
        # 2 valid members, the z-score is undefined → leave NaN so the
        # downstream rank treats those rows as "no signal".
        sigma_safe = sigma.where(sigma > 0)
        z = ret.sub(mu, axis=0).div(sigma_safe, axis=0)

        # ------------------------------------------------------------------
        # 3. Eligibility mask: enough history AND a finite z.
        # ------------------------------------------------------------------
        # cumcount of valid bars per asset (strictly causal).
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & z.notna()
        z_masked = z.where(eligible, other=np.nan)

        # ------------------------------------------------------------------
        # 4. Rank ascending — rank 1 = most negative z = strongest reversal
        #    candidate. ``method='first'`` deterministic tie-break (column
        #    order); the order matches the input columns so behavior is
        #    reproducible across runs.
        # ------------------------------------------------------------------
        ranks = z_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)
        chosen = (ranks <= self.top_k).astype(float)

        # ------------------------------------------------------------------
        # 5. Within-set weighting.
        # ------------------------------------------------------------------
        if self.weighting == "equal":
            row_sum = chosen.sum(axis=1).replace(0, np.nan)
            w_raw = chosen.div(row_sum, axis=0)
        else:  # inverse_vol
            # Daily log-returns for vol estimation. Use shift(1) so the
            # vol at bar t excludes today's return — strictly causal vis-a-vis
            # the *return-on-position* at t+1.
            daily_ret = np.log(close).diff(1)
            vol = daily_ret.rolling(self.vol_window, min_periods=self.vol_window).std(ddof=0)
            vol = vol.where(vol > 0)
            inv_vol = 1.0 / vol
            # Apply selection mask, then renormalize each row.
            sel = inv_vol.where(chosen > 0, other=np.nan)
            row_sum = sel.sum(axis=1, skipna=True).replace(0, np.nan)
            w_raw = sel.div(row_sum, axis=0)
            # Fall back to equal-weight rows where vol was NaN for every
            # selected asset (shouldn't happen given min_valid_history >
            # vol_window in any sensible configuration, but stay defensive).
            missing = w_raw.isna().all(axis=1) & (chosen.sum(axis=1) > 0)
            if missing.any():
                eq = chosen.div(chosen.sum(axis=1).replace(0, np.nan), axis=0)
                w_raw = w_raw.where(~missing, other=eq)

        w = w_raw.fillna(0.0) * self.target_gross

        # ------------------------------------------------------------------
        # 6. Holding-period gating. Between rebalance bars carry forward
        #    the prior weights. Implemented with a boolean mask + ffill,
        #    same pattern as cs_momentum.
        # ------------------------------------------------------------------
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
