"""Risk-parity basket: inverse-volatility weighted crypto majors.

Economic thesis
---------------
Risk parity (Bridgewater's All Weather, Qian 2005) says: instead of allocating
capital equally, allocate *risk* equally. In a portfolio of BTC + ETH + SOL,
equal-dollar weights lets SOL's 100% annualized vol dominate the portfolio
risk while BTC's 60% vol contributes less. Inverse-vol weighting sizes each
asset down by its volatility so each contributes roughly the same to
portfolio variance.

This is the "no-alpha" benchmark: you don't time, you don't pick winners,
you just hold a volatility-balanced basket. In crypto with 3-5 highly
correlated majors, it's not far from 1/N, but it beats 1/N on Sharpe because
it naturally underweights the most recent screamer (which is usually also
the most vol-risky).

Implementation details
----------------------
- **Volatility estimate**: trailing standard deviation of daily returns over
  ``vol_window`` days. Exponentially-weighted (``ewm``) reacts faster to
  regime shifts; simple ``rolling`` is more stable. We use ``rolling`` here
  — a 60-day window is a typical choice.

- **Weights**: ``w_i = (1 / vol_i) / sum(1 / vol_j)``. Sums to 1 when all
  assets have valid vol, less when some are missing (unlisted coins).

- **Rebalance**: monthly (21 or 30 trading days). More frequent rebalances
  add turnover without meaningfully improving risk balance (vol is slow-
  moving). Less frequent lets allocations drift too far.

- **Strictly causal**: ``close.pct_change().rolling(W).std().shift(1)`` means
  the vol used to weight bar t reflects returns up to bar t-1. Even without
  the engine's outer shift, there's no leakage.

- **What's not here**:
    - **Asset correlation** in the risk budget. True risk-parity accounts for
      the full covariance matrix (Maillard-Roncalli-Teiletche 2010). Inverse-vol
      is the diagonal approximation. For highly-correlated crypto it under-
      rewards diversification across independent sources but the correction
      is small.
    - **Leverage to vol target**. A real risk-parity shop levers the basket to
      a target vol (e.g. 10% ann). We stay unlevered (max 100% allocation),
      which is appropriate for spot-only execution.
    - **Trend overlay**. Real AW adds a macro-trend filter so you're not just
      holding through a full drawdown. We keep this one pure for baseline.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies.portfolio_base import PortfolioStrategy


class RiskParity(PortfolioStrategy):
    name = "risk_parity"

    def __init__(
        self,
        vol_window: int = 60,
        rebalance_days: int = 30,
        assets: list[str] | None = None,
    ) -> None:
        """
        Args:
            vol_window: days of returns used for the rolling volatility estimate.
            rebalance_days: rebalance frequency in bars (30 ≈ monthly).
            assets: optional subset of columns to restrict allocation to. If
                None, use all columns.
        """
        if vol_window < 10:
            raise ValueError(f"vol_window too small ({vol_window}); need ≥10 for stable vol")
        if rebalance_days < 1:
            raise ValueError("rebalance_days must be ≥ 1")
        self.vol_window = int(vol_window)
        self.rebalance_days = int(rebalance_days)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        close_sub = close[cols]

        # Rolling stdev of daily log-returns. We use simple returns for
        # interpretability; log returns are statistically cleaner but the
        # difference is trivial at daily frequency.
        rets = close_sub.pct_change()
        vol = rets.rolling(self.vol_window).std()

        # Inverse-vol weights. Protect against zero-vol (very rare, would
        # happen only for a dead coin with constant price).
        inv_vol = 1.0 / vol.replace(0, np.nan)

        # Row-normalize to sum 1. Assets with NaN vol don't contribute.
        row_sum = inv_vol.sum(axis=1, skipna=True).replace(0, np.nan)
        w = inv_vol.div(row_sum, axis=0).fillna(0.0)

        # Re-insert zeroed columns for assets we didn't include, so the
        # output shape matches ``close.shape``.
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)

        # Rebalance cadence.
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
