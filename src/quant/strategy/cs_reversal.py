"""Cross-sectional short-horizon reversal.

Economic thesis
---------------
Across a basket of assets, the **losers of the last few days tend to bounce**
relative to the winners over the next few days. This is the mirror image of
cross-sectional momentum and lives at a completely different horizon:

  - Lo & MacKinlay (1990), "When Are Contrarian Profits Due to Stock Market
    Overreaction?" — documents 1-week reversal in US equities, attributable
    primarily to short-term overreaction rather than to lead-lag effects.
  - Jegadeesh (1990), "Evidence of Predictable Behavior of Security Returns"
    — formal test of monthly reversal in NYSE / AMEX 1934-1987 with t-stats
    that survive almost every published sub-period.
  - Jegadeesh & Titman (1995), "Overreaction, Delayed Reaction, and
    Contrarian Profits" — the short-horizon reversal coexists with
    medium-horizon momentum (3-12 month). They are not in conflict; they
    operate at different time scales and different psychological drivers
    (microstructure noise + liquidity provision at the short end vs.
    underreaction-to-news at the medium end).
  - Nagel (2012), "Evaporating Liquidity" — links the short-term reversal
    premium directly to compensation for liquidity provision, which is
    why it shrinks (but does not vanish) in calmer markets.

Why this is genuinely new in this repository
--------------------------------------------
The repo already ships `cs_momentum` (winners, 28-day lookback, top-K
selection), `dual_momentum` / `dual_momentum_v2` (12-month sign-based
rotation), `trend_following` (Donchian breakouts), and `bb_reversion`
(single-asset Bollinger-band mean reversion with trend filter).

`cs_reversal` differs from each:

  - vs `cs_momentum`: mathematical opposite — buys the **bottom-ranked**
    assets over a **short** (1-10 day) lookback, vs top-ranked over a
    medium-term lookback. The two strategies are designed to be
    near-orthogonal across regimes by construction.
  - vs `bb_reversion`: cross-sectional, not single-asset.
    `bb_reversion` reverts each asset toward its own moving mean;
    `cs_reversal` reverts each asset toward the cross-sectional mean
    of the basket. Different signal source, different basket dynamics.
  - vs the trend / dual-momentum family: holds losers, not winners.

This is the missing piece in the repository's "mean-reversion vs trend"
spectrum, completing the diagonal in the literature 2-by-2 of
{short / long horizon} and {single-asset / cross-sectional}.

Signal construction
-------------------
For a wide close panel ``close`` (ts by asset):

  1. ``ret_t = close.pct_change(lookback)``   (strictly backward)
  2. Eligibility mask: asset must have ≥ ``min_valid_history`` non-NaN
     closes ending at t. Suppresses just-listed names with first-week
     anomalies.
  3. (Optional) Long-term trend filter: ``close_t > SMA_{trend_window}(t-1)``.
     This is the Connors-style regime guard, applied cross-sectionally:
     we only buy losers that remain above their long-term average
     (i.e. dips within an uptrend), avoiding catching falling knives in
     a bear regime.
  4. Rank cross-sectionally by ``ret_t`` **ascending** (lowest = top buy
     candidate). Take bottom-K eligible assets.
  5. Equal-weight inside the selected set. Row sum = 1 if any asset is
     selected, else 0 (full cash).
  6. Holding-period gating: rebalance every ``holding_period`` bars; in
     between, weights ffill.

Causality: ``pct_change(lookback)`` at bar t uses ``close[t]`` and
``close[t-lookback]``. The PortfolioEngine then ``shift(1)``s the weight
matrix before fills, so a signal computed at end-of-t is executed at
t+1's close. No look-ahead.

Default parameters (literature, not tuned)
------------------------------------------
- ``lookback = 5``        — Lo-MacKinlay (1990), Nagel (2012) operate at
                            1-week horizon
- ``bottom_k = 3``        — same selection breadth as the existing
                            ``cs_momentum`` for clean comparability
- ``holding_period = 5``  — symmetric with the lookback; equal to the
                            "1-week-on / 1-week-off" cadence in Lo-MacKinlay
- ``trend_window = 200``  — Connors-style long-term filter, matches the
                            BBReversion default
- ``use_trend_filter = True`` — on by default for the same reason as
                            BBReversion: a counter-trend bet inside a bear
                            regime is the classic mean-reversion blow-up

What is intentionally *not* here
--------------------------------
- Shorting the winners. The classic Lo-MacKinlay test is long-loser /
  short-winner, doubling the spread. The PortfolioEngine in this repo is
  long-only — adding a short leg would require new engine plumbing and
  expand scope beyond a single-strategy addition. Long-only loser-bucket
  is the dominant half of the original spread (the loser leg of
  Jegadeesh-Titman 1995 Table II is responsible for ~70% of the long-short
  return), so this captures the bulk of the documented edge.
- Volatility weighting inside the bucket. Equal-weight matches
  ``cs_momentum`` for direct comparability; the natural upgrade is
  inverse-vol, easy to bolt on later.
- Microstructure / bid-ask cost modelling beyond the flat fee. At a
  5-day cadence on daily bars this matters less than at 1-day cadence;
  documented in the research note.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CSReversal(PortfolioStrategy):
    """Cross-sectional short-horizon mean reversion: buy recent losers."""

    name = "cs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        bottom_k: int = 3,
        holding_period: int = 5,
        trend_window: int = 200,
        use_trend_filter: bool = True,
        min_valid_history: int = 30,
    ) -> None:
        """
        Args:
            lookback: days used to compute the short-horizon return that
                drives the cross-sectional ranking. Literature centre is
                ~5 days (1 week) for equities and FX.
            bottom_k: number of bottom-ranked (loser) assets to hold each
                rebalance. Equal-weighted inside the bucket.
            holding_period: bars between rebalances. Set equal to the
                lookback so each signal has the full reversion window.
            trend_window: rolling window for the long-term SMA trend
                filter. 200 mirrors the Connors / BBReversion default.
            use_trend_filter: when True, only assets whose close is above
                their own ``trend_window``-day SMA are eligible. Suppresses
                catching falling knives during bear regimes. Set False
                only for ablation; the on/off is a design decision, not a
                tunable knob.
            min_valid_history: required non-NaN close history before an
                asset is eligible for selection. Filters out just-listed
                names that distort early-sample ranks.
        """
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        if bottom_k < 1:
            raise ValueError(f"bottom_k must be >= 1, got {bottom_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if min_valid_history < 1:
            raise ValueError(f"min_valid_history must be >= 1, got {min_valid_history}")
        self.lookback = int(lookback)
        self.bottom_k = int(bottom_k)
        self.holding_period = int(holding_period)
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.min_valid_history = int(min_valid_history)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Short-horizon return — strictly backward (uses close[t] and
        # close[t-lookback]). The engine will shift the resulting weights
        # by one more bar before execution.
        ret = close.pct_change(self.lookback)

        # Eligibility: enough history + finite return.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ret.notna()

        # Optional trend filter — only buy losers inside a long-term
        # uptrend. Shifted by one bar so today's close is not in the
        # rolling window it's being compared against (causality).
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
            eligible = eligible & in_uptrend

        # Hide ineligibles before ranking — None ranks are excluded from
        # nsmallest semantics.
        ret_masked = ret.where(eligible, other=np.nan)

        # Rank ascending: lowest return → rank 1 → top buy candidate.
        # method='first' breaks ties deterministically.
        ranks = ret_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)

        chosen = (ranks <= self.bottom_k).astype(float)

        # Equal-weight within the selected bucket. Empty rows stay flat.
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Holding-period gating: keep weights between rebalances. Cuts
        # turnover proportionally to the holding period — at a 5-day
        # cadence the daily L1 turnover drops by roughly 5x, which is
        # the same proportional reduction in transaction costs.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
