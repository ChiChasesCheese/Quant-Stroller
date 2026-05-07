"""MomentumTiltedRP — UniversalRP + cross-sectional momentum tilt.

Extends UniversalRP with one attack layer: a **cross-sectional momentum
tilt** that boosts weights of assets with strong recent (6-1) return
z-scores and shrinks those with weak momentum.

Layers (all strictly causal via ``shift(1)`` on every rolling stat):

    1. Inverse-volatility base weights          — Qian 2005
    2. Cross-sectional momentum tilt            — Jegadeesh-Titman 1993
       w_i *= (1 + z_i).clip(0, 2)
       where z_i is the cross-sectional z-score of 6-1 momentum.
       The clip means:
         - z ≥ +1  →  2× weight (cap)
         - z =  0  →  unchanged
         - z ≤ -1  →  0× weight  (effectively kicks out weak names)
    3. Per-asset regime filter (MA 50/200)      — classic trend overlay
       Independent safety net; guards against the momentum-high-on-a-
       collapsing-asset case.
    4. Monthly rebalance                        — turnover control
    5. Portfolio vol targeting                  — realized-vol throttle

Why this is defensible against overfitting:
  - Momentum lookback (126d / skip 21d) is the 30-year Jegadeesh-Titman
    standard, not a hyper-optimized number.
  - The tilt formula ``(1 + z).clip(0, 2)`` has no tunable knobs.
  - All other parameters (vol_window, regime MAs, target_vol) inherit
    from UniversalRP's already-defaults.
  - We validate OOS via walk-forward — if the extra layer overfits,
    OOS Sharpe will degrade vs UniversalRP.

Expected behavior vs UniversalRP:
  - Turnover ↑ (2-4×) because tilt changes monthly with momentum
  - CAGR ↑ in diverging universes (sector-rotation, crypto with alt-cycles)
  - MaxDD ≈ same (regime + vol-target still own the drawdown floor)
  - Sharpe ↑ if momentum's positive Sharpe contribution exceeds fee drag
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.regime import apply_vol_target
from quant.strategy.universal_rp import per_asset_regime_mask


def cross_sectional_momentum_zscore(
    close: pd.DataFrame,
    lookback: int = 126,
    skip: int = 21,
) -> pd.DataFrame:
    """Cross-sectional z-score of (t-skip) vs (t-lookback) price return.

    6-1 momentum: buy what's been strong over the last 6 months, excluding
    the most recent month (the 1-month-out period is dominated by
    short-term reversal, not momentum — a 30-year finding).

    Returns a DataFrame with the same shape as ``close``, with one
    z-score per (date, asset). NaN where a row has <2 valid assets.
    Strictly causal via ``shift(1)``.
    """
    # Raw 6-1 momentum: price at t-skip vs price at t-lookback.
    # Equivalent: close.shift(skip).pct_change(lookback - skip).
    # We use the explicit form for clarity.
    mom = close.shift(skip) / close.shift(lookback) - 1.0

    # Cross-sectional z-score per row (over assets, not over time).
    # This is the key — we compare assets to *each other* at each date,
    # not to the same asset's own history. Asness-Moskowitz canonical form.
    cs_mean = mom.mean(axis=1, skipna=True)
    cs_std = mom.std(axis=1, skipna=True).replace(0, np.nan)
    z = mom.sub(cs_mean, axis=0).div(cs_std, axis=0)

    # Causality: z at close of day t must not be visible until t+1.
    return z.shift(1)


class MomentumTiltedRP(PortfolioStrategy):
    """Inverse-vol + cross-sectional momentum tilt + regime + vol target.

    Args mirror UniversalRP; momentum adds only ``mom_lookback`` and
    ``mom_skip`` (both pinned to the Jegadeesh-Titman standard).
    """

    name = "momentum_tilted_rp"

    def __init__(
        self,
        vol_window: int = 60,
        rebalance_days: int = 30,
        regime_fast: int = 50,
        regime_slow: int = 200,
        mom_lookback: int = 126,
        mom_skip: int = 21,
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
        if mom_skip >= mom_lookback:
            raise ValueError("mom_skip must be < mom_lookback")
        self.vol_window = int(vol_window)
        self.rebalance_days = int(rebalance_days)
        self.regime_fast = int(regime_fast)
        self.regime_slow = int(regime_slow)
        self.mom_lookback = int(mom_lookback)
        self.mom_skip = int(mom_skip)
        self.target_vol = float(target_vol)
        self.vol_target_window = int(vol_target_window)
        self.max_leverage = float(max_leverage)
        self.periods_per_year = int(periods_per_year)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        sub = close[cols]

        # -------- Layer 1: inverse-vol base --------
        rets = sub.pct_change()
        vol = rets.rolling(self.vol_window).std().shift(1)
        inv_vol = 1.0 / vol.replace(0, np.nan)

        # -------- Layer 2: cross-sectional momentum tilt --------
        z = cross_sectional_momentum_zscore(sub, self.mom_lookback, self.mom_skip)
        # tilt = 1 + z, clipped to [0, 2]. Assets with z <= -1 get 0 weight.
        tilt = (1.0 + z).clip(lower=0.0, upper=2.0)

        # -------- Layer 3: per-asset regime mask --------
        bull = per_asset_regime_mask(sub, self.regime_fast, self.regime_slow)

        # Combine multiplicatively. Any NaN → 0 (no allocation).
        raw = (inv_vol * tilt * bull).fillna(0.0)

        # Row-normalize so that when the full universe is bull AND has
        # spread-out z-scores, weights sum to 1. Preserve the "partial
        # deploy when universe is half-bearish" semantics by NOT forcing
        # the row sum to 1 — but we DO cap at 1 to avoid overshoot from
        # tilt blowing past 1.0.
        row_sum = raw.sum(axis=1).replace(0, np.nan)
        # The key: divide by max(row_sum, N_bull) where N_bull is the number
        # of currently-bull assets. This means:
        #   - All bull with z=0 everywhere → row_sum = sum(inv_vol), divide
        #     by same value → sums to 1 ✓
        #   - Half bear → half the mass is 0, row_sum reflects only bull
        #     half's weight, divide → sums to 1 ✓ ... but we actually want
        #     partial deploy here.
        # Simpler path: always divide by max(row_sum of a hypothetical
        # all-bull-all-tilt-1 scenario). That's just sum(inv_vol) over
        # THE FULL universe.
        full_inv_vol_sum = inv_vol.sum(axis=1).replace(0, np.nan)
        w = raw.div(full_inv_vol_sum, axis=0).fillna(0.0)
        # This gives a 0-1 allocation that is <1 when the universe is
        # partially bear (bearish assets contribute 0 via the mask), and
        # ≈1 when it's fully bull with tilt averaging ~1.

        # -------- Layer 4: rebalance cadence --------
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # Shape alignment to caller's panel.
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)

        # -------- Layer 5: portfolio vol target --------
        w = apply_vol_target(
            w,
            close,
            target_vol=self.target_vol,
            vol_window=self.vol_target_window,
            max_leverage=self.max_leverage,
        )
        return w
