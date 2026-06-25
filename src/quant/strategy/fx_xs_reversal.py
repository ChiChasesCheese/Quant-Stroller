"""Cross-sectional, dollar-neutral FX short-horizon reversal strategy.

Mechanism
---------
Across a panel of free-floating major currencies vs USD, rank by trailing
``lookback``-day long-foreign log return. *Short* the top-K winners
(over-extended foreign currencies) and *long* the bottom-K losers
(over-sold foreign currencies). Hold ``holding_period`` days then re-rank.
The dollar-neutral construction means the strategy has no USD beta — its
PnL comes from the cross-sectional dispersion of FX reversal.

This is intentionally distinct from every family already on ``main`` and
already in ``REJECTED``:

  - Not pairs / cointegration: no fixed pair, no spread z-score, no
    Engle-Granger / Johansen test.
  - Not TSMOM: sign is *reversal* (short winners, long losers), and the
    selection is *cross-sectional rank*, not own-trend direction.
  - Not turn-of-month / calendar: rebalance triggers are purely indicator
    driven (rolling rank), not date-of-month based.
  - Not BAB / 52-week-high / value: signal lives at the 1-2 week horizon,
    not multi-month nor multi-year.
  - Not vol-managed: weights are signed-ranks, not inverse-vol scaling.

Construction
------------
For each bar t and each currency c with valid 5-day return at t:

    F_{c,t} = FXReversalFactor(lookback).compute(close_c).iloc[t]
            = log(close_{c, t-lookback}) - log(close_{c,t})

(Sign convention: F > 0 means the foreign currency rallied vs USD — a
candidate to short.)

At each rebalance bar t_r (``t_r mod holding_period == 0``):
  - Drop currencies with NaN factor at t_r (e.g. Euro pre-1999).
  - Drop currencies whose close at t_r falls inside the SNB peg band
    (Switzerland Sep-2011 → Jan-2015) — passed in as ``blackout_mask``
    by the consumer; alternatively encoded as NaN ``close`` upstream.
  - Sort currencies by F at t_r. Let N = number of valid currencies.
  - Pick top-K = bottom-K = ``max(1, round(quantile * N))``.
  - Short top-K with weight ``-0.5 / K`` each, long bottom-K with weight
    ``+0.5 / K`` each. Gross exposure = 1.0, net = 0.

Between rebalance bars, weights are forward-filled (the position is
held). At the next rebalance the weights are recomputed in full.

Causality
---------
``target_weights(close)`` returns weights *aligned with the close index*,
computed using ``close[: t]`` only. The consumer must ``shift(1)`` before
applying the weights to forward returns; this strategy does **not** do
the shift internally because doing so would couple weight assignment to
the consumer's PnL accounting convention. Tests assert truncation-
invariance: ``target_weights(close.iloc[:n])[: n-1]`` must equal
``target_weights(close)[: n-1]``.

Why a fixed holding period instead of "hold until factor crosses zero"
----------------------------------------------------------------------
Reversal positions can run for weeks if the loser keeps making fresh
lows; without a hard time-stop the strategy slides into a contrarian
buy-the-dip trade and inherits a momentum-reversal regime hangover. A
fixed ``holding_period`` of 5-10 days keeps the strategy honest to its
short-horizon premise. Same discipline as ``BBReversion.max_hold``.

What is intentionally *not* here
--------------------------------
- Volatility-scaled position sizing per currency. Optional knob, but
  imposes a free parameter and bakes in a vol-targeting assumption that
  belongs at the portfolio level, not inside the factor.
- Asymmetric leg sizing (more short than long, or vice versa). Symmetric
  is the literature default; let any asymmetry be a portfolio overlay.
- Cost models. The harness applies a per-rebalance cost in bps; the
  Strategy class itself remains cost-blind.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.fx_reversal import FXReversalFactor
from quant.strategy.long_short_base import LongShortStrategy


class FXXSReversal(LongShortStrategy):
    """Dollar-neutral cross-sectional FX reversal."""

    def __init__(
        self,
        lookback: int = 5,
        holding_period: int = 5,
        quantile: float = 0.30,
    ) -> None:
        """
        Args:
            lookback: trailing window for the reversal factor (days). Sweep
                range used in research is [3, 10]; default 5 matches the
                short end of Lo-MacKinlay reversal horizons.
            holding_period: bars between rank refresh and rebalance. Must be
                >= 1. Daily refresh (=1) drives high turnover; weekly (=5)
                is the literature default and the configuration that
                survives realistic cost in the harness.
            quantile: fraction of the valid universe to put in each leg per
                rebalance. ``0.30`` means top-30% short / bottom-30% long,
                so 60% of the universe is sized at each rebalance; the rest
                is flat. ``round(quantile * N)`` is taken, with a minimum
                of 1 currency per leg.
        """
        if not 2 <= lookback <= 30:
            raise ValueError(f"lookback must be in [2, 30], got {lookback}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if not 0.0 < quantile <= 0.5:
            raise ValueError(f"quantile must be in (0, 0.5], got {quantile}")
        self.lookback = int(lookback)
        self.holding_period = int(holding_period)
        self.quantile = float(quantile)
        self.factor = FXReversalFactor(lookback=self.lookback)
        self.name = f"fx_xs_rev_l{self.lookback}_h{self.holding_period}_q{self.quantile:g}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] < 2:
            raise ValueError(f"cross-sectional strategy needs >= 2 columns, got {close.shape[1]}")

        # Per-currency factor, kept aligned with the input panel.
        f_cols = {
            col: self.factor.compute(close[[col]].rename(columns={col: "close"}))
            for col in close.columns
        }
        factor_df = pd.DataFrame(f_cols, index=close.index)

        n_rows = len(close.index)
        weights = pd.DataFrame(0.0, index=close.index, columns=close.columns, dtype=float)

        # Determine rebalance bars. Anchor on the first index for which the
        # factor has *any* valid value across the panel — earlier rows can't
        # rank anyway, and anchoring later would silently waste data.
        any_valid = factor_df.notna().any(axis=1).to_numpy()
        if not any_valid.any():
            return weights
        first_valid = int(np.argmax(any_valid))

        rebalance_rows = list(range(first_valid, n_rows, self.holding_period))

        last_w: pd.Series | None = None
        for r_idx, t in enumerate(rebalance_rows):
            row = factor_df.iloc[t].dropna()
            n_valid = len(row)
            if n_valid < 2:
                # Not enough peers to rank — carry forward the flat (or last)
                # weight to the next chunk so the consumer doesn't see jumps.
                w = (
                    last_w.reindex(close.columns).fillna(0.0)
                    if last_w is not None
                    else pd.Series(0.0, index=close.columns)
                )
            else:
                k = max(1, round(self.quantile * n_valid))
                # Stable ordering by factor; ties broken by column name.
                ranked = row.sort_values(kind="mergesort")
                long_names = ranked.index[:k]
                short_names = ranked.index[-k:]
                w = pd.Series(0.0, index=close.columns)
                w.loc[long_names] = 0.5 / k
                w.loc[short_names] = -0.5 / k
            last_w = w

            # Apply this weight to the holding window [t, t+holding_period).
            t_end = rebalance_rows[r_idx + 1] if r_idx + 1 < len(rebalance_rows) else n_rows
            weights.iloc[t:t_end] = w.to_numpy()

        return weights
