"""TopKMomentumRP — select top-K momentum winners, inverse-vol weight inside.

This is the textbook cross-sectional momentum implementation (Jegadeesh-
Titman 1993; Asness et al. 2013). Instead of a soft z-score *tilt* over
the whole universe — which failed on small N because z-score noise
dominated signal — we do the hard version:

  1. Rank all assets by their 6-1 momentum (price 1 month ago vs price 7
     months ago; skip the last 1 month because short-term return is
     reversal, not trend).
  2. Keep only the **top K** (default: N // 3, a classic quintile-ish
     cutoff).
  3. Inside the kept set, apply the same UniversalRP stack: inverse-vol
     weights × per-asset regime filter × portfolio vol target.

Why top-K over z-score tilt:
  - With N=11 the z-score distribution has only 11 points — its mean and
    std are noisy estimates. Tilting by z_i is picking up noise.
  - Top-K throws away the noise: it says "rank is a robust statistic even
    for small N, the magnitude of the z-score is not". You trust the
    ordering, not the distance.
  - Literature support: Asness' original momentum paper used the Fama-
    French decile sorts, which are a top-fraction cutoff, not a tilt.

Parameters pinned (no curve-fit):
  - Lookback 126d / skip 21d — Jegadeesh-Titman 6-1 standard (30 yrs).
  - Top fraction 1/3 — close to a top-tercile cutoff, simple fraction.
    Not tuned; only knob you might vary, but we lock it.
  - Regime MAs 50/200 — classic trend-following filter.
  - Everything else inherits UniversalRP defaults.

What to expect in OOS:
  - On small N (3-4 assets) this degenerates to holding 1-2 assets at a
    time, which is highly concentrated — expect high MaxDD swings.
  - On N=11 sectors or N=19 crypto, momentum has statistical room to
    work; OOS Sharpe should be ≥ UniversalRP if the signal is real.
  - High turnover (6-10x/yr), so fees matter. We still show it.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.strategy.momentum_tilted_rp import cross_sectional_momentum_zscore
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.regime import apply_vol_target
from quant.strategy.universal_rp import per_asset_regime_mask


class TopKMomentumRP(PortfolioStrategy):
    """Top-K cross-sectional momentum, inverse-vol inside.

    At each rebalance:
      1. Compute 6-1 momentum for every asset with valid history.
      2. Pick the top-K assets (or top_frac * N, whichever is set).
      3. Zero out weights for the rest.
      4. Inverse-vol weight within the kept set.
      5. Multiply by per-asset regime mask (MA 50/200).
      6. Apply portfolio vol targeting.

    Args:
        top_k: exact number of assets to hold. If None, uses top_frac.
        top_frac: fraction of assets to hold (e.g. 1/3). Used if top_k
            is None. Rounded up with ``ceil``.
        vol_window: inverse-vol base window.
        rebalance_days: rebalance cadence.
        regime_fast/slow: per-asset MA regime filter.
        mom_lookback/skip: Jegadeesh-Titman 6-1 (126/21).
        target_vol: portfolio realized vol target.
        periods_per_year: 365 for crypto, 252 for equity.
        assets: optional subset.
    """

    name = "topk_momentum_rp"

    def __init__(
        self,
        top_k: int | None = None,
        top_frac: float = 1.0 / 3,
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
        if top_k is not None and top_k < 1:
            raise ValueError("top_k must be >= 1")
        if top_frac <= 0 or top_frac > 1:
            raise ValueError("top_frac must be in (0, 1]")
        if mom_skip >= mom_lookback:
            raise ValueError("mom_skip must be < mom_lookback")
        self.top_k = top_k
        self.top_frac = float(top_frac)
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

    def _resolve_k(self, n_valid: int) -> int:
        if self.top_k is not None:
            return min(self.top_k, n_valid)
        return max(1, math.ceil(n_valid * self.top_frac))

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        sub = close[cols]

        # -------- Momentum (raw return, not z-score; we only need rank) --------
        # Raw 6-1 momentum. NaN for assets without enough history.
        mom = sub.shift(self.mom_skip) / sub.shift(self.mom_lookback) - 1.0
        mom = mom.shift(1)  # causality: t-close momentum acts at t+1

        # -------- Top-K selection per row --------
        # For each date, rank and keep top-K. NaN momentum = excluded.
        def select_topk(row: pd.Series) -> pd.Series:
            valid = row.dropna()
            if len(valid) == 0:
                return pd.Series(0.0, index=row.index)
            k = self._resolve_k(len(valid))
            # method='first' for deterministic tie-breaking
            ranks = valid.rank(ascending=False, method="first")
            selected = (ranks <= k).astype(float)
            return selected.reindex(row.index, fill_value=0.0)

        # Apply row-wise. For long panels this is the hot loop but N is
        # tiny (rows × columns) and once-per-date, so it's fine.
        selection = mom.apply(select_topk, axis=1)

        # -------- Inverse-vol weights (on the kept set) --------
        rets = sub.pct_change()
        vol = rets.rolling(self.vol_window).std().shift(1)
        inv_vol = (1.0 / vol.replace(0, np.nan)).fillna(0.0)

        # Mask inv_vol by the top-K selection, then normalize within row.
        raw = inv_vol * selection
        row_sum = raw.sum(axis=1).replace(0, np.nan)
        w = raw.div(row_sum, axis=0).fillna(0.0)
        # After this, weights among the kept K sum to 1 (full deployment
        # into the K winners). We'll let regime mask + vol target shrink
        # from there.

        # -------- Per-asset regime mask (independent safety) --------
        bull = per_asset_regime_mask(sub, self.regime_fast, self.regime_slow)
        w = w * bull
        # After masking, weights may sum to <1 (some winners in bear regime
        # get zeroed — correct behavior, leave that capital in cash).

        # -------- Rebalance cadence --------
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # Shape alignment.
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)

        # -------- Vol target --------
        w = apply_vol_target(
            w,
            close,
            target_vol=self.target_vol,
            vol_window=self.vol_target_window,
            max_leverage=self.max_leverage,
        )
        return w
