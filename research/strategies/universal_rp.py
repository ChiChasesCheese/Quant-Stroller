"""UniversalRP — asset-class-agnostic version of the v2-RP stack.

The three ingredients that made v2-RP work in crypto are *not* crypto-
specific; they are generic risk-control primitives. This module factors
them out so the same stack runs on equities, bonds, commodities, or a
single asset — with no special-case code.

    1. Inverse-volatility base weights (Qian 2005).
       With N=1 this degenerates to w=1.0 on the sole asset; the module
       still works — the remaining two layers act as managed-vol overlay.

    2. Per-asset regime filter.
       Each asset's weight is zeroed when its own fast MA < slow MA.
       So the universe dynamically shrinks to "bull-regime" assets;
       capital goes to cash when all are bearish.

    3. Portfolio vol targeting.
       Rescale the final weight vector so *realized* portfolio vol
       matches ``target_vol`` (capped at 1x leverage for spot).

All three are strictly causal (every rolling stat is ``shift(1)``-ed).
The strategy interface is the standard ``PortfolioStrategy``; no extra
parameters are needed at call time.

Why this is harder to curve-fit than cross-sectional or trend strategies:
  - Inverse-vol uses only per-asset vol, no cross-sectional rank.
  - Regime filter is the well-known 50/200 SMA, not tuned.
  - Vol target is a hard contract ("keep realized vol at X"), not a free
    parameter optimized for Sharpe.
  There are essentially 3 knobs (vol_window, regime MAs, target_vol) and
  each has a default with decades of academic support.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies.portfolio_base import PortfolioStrategy
from research.strategies.regime import apply_vol_target


def per_asset_regime_mask(
    close: pd.DataFrame,
    fast: int = 50,
    slow: int = 200,
) -> pd.DataFrame:
    """1 where asset's fast MA > slow MA (bull), 0 where bear or NaN history.

    Strictly causal via ``shift(1)`` on both MAs.
    """
    fast_ma = close.rolling(fast, min_periods=fast).mean().shift(1)
    slow_ma = close.rolling(slow, min_periods=slow).mean().shift(1)
    bull = (fast_ma > slow_ma).fillna(False).astype(float)
    return bull


class UniversalRP(PortfolioStrategy):
    """Asset-class-agnostic inverse-vol + regime + vol-target portfolio.

    Args:
        vol_window: trailing window for per-asset vol estimate (days).
        rebalance_days: how often to re-compute weights. 30 = monthly.
        regime_fast, regime_slow: SMA periods for the per-asset regime gate.
        target_vol: annualized portfolio vol target. Use 0.25 for crypto,
            0.15 for equity-heavy, 0.10 for bond-heavy. The vol target
            *only* rescales down; it never levers above ``max_leverage``.
        vol_target_window: rolling window for *portfolio* realized vol.
        max_leverage: upper bound on the vol-target multiplier. 1.0 for
            spot-only; a real risk-parity shop would use 2-3x.
        periods_per_year: 365 for crypto daily, 252 for equity daily.
        assets: optional subset of close columns to trade. If None, all.
    """

    name = "universal_rp"

    def __init__(
        self,
        vol_window: int = 60,
        rebalance_days: int = 30,
        regime_fast: int = 50,
        regime_slow: int = 200,
        target_vol: float = 0.15,
        vol_target_window: int = 30,
        max_leverage: float = 1.0,
        periods_per_year: int = 252,
        assets: list[str] | None = None,
    ) -> None:
        if vol_window < 10:
            raise ValueError(f"vol_window too small: {vol_window}")
        if regime_fast >= regime_slow:
            raise ValueError("regime_fast must be < regime_slow")
        self.vol_window = int(vol_window)
        self.rebalance_days = int(rebalance_days)
        self.regime_fast = int(regime_fast)
        self.regime_slow = int(regime_slow)
        self.target_vol = float(target_vol)
        self.vol_target_window = int(vol_target_window)
        self.max_leverage = float(max_leverage)
        self.periods_per_year = int(periods_per_year)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        sub = close[cols]

        # -------- Layer 1: inverse-vol base weights --------
        rets = sub.pct_change()
        vol = rets.rolling(self.vol_window).std().shift(1)
        inv_vol = 1.0 / vol.replace(0, np.nan)
        # Row-normalize so weights sum to 1 when all assets have valid vol.
        row_sum = inv_vol.sum(axis=1, skipna=True).replace(0, np.nan)
        w = inv_vol.div(row_sum, axis=0).fillna(0.0)

        # -------- Layer 2: per-asset regime mask --------
        bull = per_asset_regime_mask(sub, self.regime_fast, self.regime_slow)
        # Align mask to weights' columns
        bull = bull.reindex(columns=w.columns, fill_value=0.0)
        w = w * bull
        # After masking, weights may no longer sum to 1. We DO NOT re-normalize
        # to 1 here — the rationale is that if half the universe is bear,
        # holding only the bull half at original weights correctly expresses
        # "deploy 50% of capital, keep 50% cash". Re-normalizing would force
        # full deployment into a shrinking universe, which increases
        # concentration and defeats the regime filter's purpose.

        # -------- Layer 3: rebalance cadence (reduce turnover) --------
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # Re-insert zeroed columns for any non-traded assets so the output
        # shape matches the caller's panel.
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)

        # -------- Layer 4: portfolio vol target --------
        w = apply_vol_target(
            w,
            close,
            target_vol=self.target_vol,
            vol_window=self.vol_target_window,
            max_leverage=self.max_leverage,
        )
        return w
