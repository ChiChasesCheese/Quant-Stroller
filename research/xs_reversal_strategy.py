"""Cross-sectional short-term reversal — REJECTED research implementation.

This strategy was implemented and validated on G10 FX during the 2026-05-25
research round and **rejected** (see research/rejected/xs_reversal.md): the
edge is real but fragile and regime-dependent (5-fold expanding walk-forward
mean OOS Sharpe ~0.13 with two negative folds; crypto cross-check strongly
negative). It is kept here, *outside* the production ``src/quant/strategy``
namespace, so a future round can revisit it — e.g. with a volatility/dislocation
regime filter that concentrates trading in the high-vol periods where its 2022+
strength lives. Do not allocate to it as-is.

Economic thesis (for the record)
---------------------------------
Over short horizons (days-weeks) the assets that have *under*-performed their
peers tend to bounce; recent out-performers give some back (Lehmann 1990,
Jegadeesh 1990, Lo-MacKinlay 1990). Mechanically it is liquidity provision:
leaning against uninformed flow is paid most when volatility/dislocation is
high — the opposite footprint to the repo's procyclical book.

Construction is dollar-neutral, rank-weighted (the broad cross-sectional
ordering, not a concentrated top/bottom-K bucket, which back-tests negatively),
with a holding-period turnover gate. ``target_weights`` does no internal shift;
the executor (here ``research/xs_reversal.py``) applies the one-bar fill lag.
Each row sums to ~0 (net) with gross <= 1, so it is meant for a market-neutral
executor — *not* the repository's long-only ``PortfolioEngine``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class XSReversal(PortfolioStrategy):
    """Dollar-neutral cross-sectional short-term reversal (long losers / short winners).

    Args:
        lookback: trailing window (bars) used to rank assets by past return.
            Short-term reversal lives at days-to-weeks; 21 (≈ one month) is the
            literature-standard one-month reversal horizon.
        holding_period: bars between rebalances. The signal is recomputed every
            bar but only acted on every ``holding_period`` bars (turnover
            control). 5 ≈ weekly on a daily calendar.
        min_valid_history: minimum non-NaN closes an asset needs before it is
            eligible for ranking (suppresses just-listed assets).
    """

    name = "xs_reversal"

    def __init__(
        self,
        lookback: int = 21,
        holding_period: int = 5,
        min_valid_history: int = 30,
    ) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if min_valid_history < 1:
            raise ValueError(f"min_valid_history must be >= 1, got {min_valid_history}")
        self.lookback = int(lookback)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)
        self.name = f"xs_reversal_{lookback}_{holding_period}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Trailing return: ret[t] uses close[t] and close[t-lookback] only.
        # Strictly backward-looking; the executor adds the one-bar fill lag.
        ret = close.pct_change(self.lookback, fill_method=None)

        # Eligibility: enough history AND a finite current return. ``cumsum`` of
        # the non-NaN mask is the running count of observed closes — causal.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ret.notna()

        # Contrarian signal: high for recent losers. Hide ineligibles so they
        # are dropped from the cross-sectional rank.
        signal = (-ret).where(eligible, other=np.nan)

        # Cross-sectional rank per bar (NaNs excluded from the ranking).
        # ``method='first'`` makes ties deterministic by column order.
        ranks = signal.rank(axis=1, method="first", numeric_only=True)

        # Demean the ranks so each row nets to zero -> dollar neutral. Losers
        # (high contrarian signal -> high rank) get positive weight; winners
        # negative. A row with < 2 eligible assets demeans to all-zero, i.e.
        # no spread to trade -> flat.
        centered = ranks.sub(ranks.mean(axis=1), axis=0)

        # Normalise to gross exposure 1.0 (sum of |weights| = 1). Rows with no
        # spread (denominator 0) become NaN, then 0 (flat).
        denom = centered.abs().sum(axis=1).replace(0.0, np.nan)
        w = centered.div(denom, axis=0).fillna(0.0)

        # Holding-period gate: only rebalance every ``holding_period`` bars,
        # carry weights forward in between. Identical pattern to cs_momentum.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w.ffill().fillna(0.0)

        return w
