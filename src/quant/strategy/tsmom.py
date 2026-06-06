"""TSMOM — Time-Series Momentum with per-asset volatility targeting.

Economic thesis
---------------
Time-series momentum is the statistical observation, documented by Moskowitz,
Ooi & Pedersen (2012, "Time Series Momentum", *Journal of Financial
Economics*), that an asset's *own* past 12-month return predicts the sign of
its next ~1-month return. The result holds across 58 contracts (equity
indices, FX, commodities, government bonds), four centuries when extended via
Hurst-Ooi-Pedersen (2017), and survives the full set of standard robustness
gauntlets (transaction costs, sub-sample stability, factor adjustments).

The economic logic is *not* "trends exist" — that is the conclusion, not the
mechanism. The literature cites three under-reaction channels that are
distinct from cross-sectional momentum:

  - Slow information diffusion (Hong-Stein 1999): news priced in over weeks
    not seconds. Per-asset, not cross-asset.
  - Anchoring + disposition effect (Barberis-Shleifer 2003): investors sell
    winners too soon and hold losers too long. Per-asset.
  - Risk-on / risk-off macro flows: persistent capital reallocation across
    asset classes drives co-trending moves in their respective levels.

Why this is *not* a duplicate of the existing strategies
--------------------------------------------------------
The repo already ships several momentum variants. TSMOM is a clean
complement, not a re-skin:

  - ``cs_momentum``      : cross-sectional rank, picks top-K by *relative*
                           score. TSMOM signals each asset independently.
  - ``dual_momentum``    : top-K winners vs a safe-asset binary gate.
                           TSMOM has no rank, no safe asset, no winner-take-
                           all concentration — it size-balances across
                           every asset whose own 12-month return is positive.
  - ``dual_momentum_v2`` : ensemble lookback + portfolio-level vol target.
                           TSMOM uses a single MOP-2012 lookback and
                           **per-asset** vol scaling (each asset targets its
                           own sigma slot in the portfolio), which is the
                           original MOP formulation, not a portfolio overlay.
  - ``trend_following``  : Donchian breakout — entry / exit events, no vol
                           scaling. TSMOM is a smooth, continuously updated
                           position whose magnitude reflects market state.
  - ``momentum_tilted_rp`` / ``topk_momentum_rp`` / ``universal_rp``:
                           inverse-vol RP with momentum tilts or top-K
                           overlays. TSMOM's positions are *gated by sign*,
                           not tilted by score — a negative-momentum asset
                           contributes zero, not "less than its RP weight".

These are mechanically different signals; their equity-curve correlations to
TSMOM on the *same* panel are not 1.

Signal construction (per asset, all rolling stats strictly causal)
------------------------------------------------------------------
Given a wide ``close`` panel (date x asset):

  1. r_N(t) = close_t / close_{t - N} - 1          (lookback total return)
     sign_N(t) = 1 if r_N(t) > 0 else 0            (long-only gate)

  2. sigma(t)   = std_dev(daily_log_returns, window=W) x √PPY
     vol_scale(t) = clip(target_vol / sigma(t-1), 0, max_asset_weight)

  3. raw_weight(t) = sign_N(t-1) x vol_scale(t-1)

  4. row-renormalize so each row sums to ≤ 1 (no leverage):
         w(t) = raw_weight(t) / max(1, Σ raw_weight(t))
     The residual (1 - Σ w) implicitly sits in cash.

  5. rebalance gating: weights only change on bars where the bar index is a
     multiple of ``rebalance_days``. Between rebalances the weight vector is
     held flat (forward-fill). This is the classic MOP monthly rebalance
     applied through a step function.

The ``shift(1)`` on the rolling stats *and* on the sign series is mandatory:
today's close must never be part of the rolling window or the lookback
ratio used to compute today's weight. The renormalization happens *after*
the shifts, so the only "current" data the engine sees for weight at t is
the panel up to t-1.

What is intentionally *not* here
--------------------------------
- Short legs. The PortfolioStrategy ABC contract is long-only; the rotated
  cash allocation acts as the negative-momentum "exit". The original MOP
  paper used full long-short futures; an equity-allocation rotator
  approximates that as long-or-cash, with the loss being one-sided
  downside capture in genuine bear regimes.
- Ensemble lookbacks. TSMOM uses a single 12-month signal (MOP's primary
  result). The 3/6/12 ensemble is covered by ``dual_momentum_v2``.
- Per-asset regime EMA filter. TSMOM's sign-of-return *is* the per-asset
  regime test. Adding an EMA overlay would be a separate strategy
  (``trend_following`` is exactly that variant).
- Cross-sectional ranking. By design — TSMOM's edge is that a high
  positive return on asset A and a high positive return on asset B both
  earn full allocations, regardless of which is "the winner".
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMOM(PortfolioStrategy):
    """Time-Series Momentum (Moskowitz-Ooi-Pedersen 2012), per-asset vol-targeted.

    Args:
        lookback_days: trailing return window for the momentum signal.
            MOP-2012 uses 252 trading days (12 months). 252 for equity
            calendars, 365 for 7-day crypto calendars.
        vol_window: rolling window for realized vol estimation (in bars).
            60 bars (~3 months) is MOP's choice; long enough to smooth
            spikes, short enough to react to regime change.
        target_vol: per-asset annualized vol target. 0.10 (10% ann) is the
            MOP default for the per-asset slice. The strategy targets this
            *per asset*, then renormalizes the whole portfolio to ≤1 sum.
        periods_per_year: trading days per year for vol annualization.
            252 for equity, 365 for crypto.
        rebalance_days: bars between rebalances. 21 (~1 trading month) is
            MOP; 1 = continuous re-targeting.
        max_asset_weight: cap on a single asset's weight after vol scaling.
            Default 1.0 (a single asset can take the whole book if it's
            the only positive-momentum one).
    """

    name = "tsmom"

    def __init__(
        self,
        lookback_days: int = 252,
        vol_window: int = 60,
        target_vol: float = 0.10,
        periods_per_year: int = 252,
        rebalance_days: int = 21,
        max_asset_weight: float = 1.0,
    ) -> None:
        if lookback_days < 20:
            raise ValueError(f"lookback_days too small: {lookback_days}")
        if vol_window < 5:
            raise ValueError(f"vol_window too small: {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be ≥ 1, got {periods_per_year}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be ≥ 1, got {rebalance_days}")
        if max_asset_weight <= 0:
            raise ValueError(f"max_asset_weight must be > 0, got {max_asset_weight}")
        self.lookback_days = int(lookback_days)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.periods_per_year = int(periods_per_year)
        self.rebalance_days = int(rebalance_days)
        self.max_asset_weight = float(max_asset_weight)
        self.name = f"tsmom_L{lookback_days}_v{vol_window}_t{target_vol:g}_r{rebalance_days}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Causal momentum sign. ``pct_change(N)`` at row t is
        # close_t / close_{t-N} - 1; we then shift by 1 so today's row's
        # weight depends only on data up to t-1.
        mom = close.pct_change(self.lookback_days).shift(1)
        sign = (mom > 0).astype(float).where(mom.notna(), 0.0)

        # Causal realized vol. Daily log returns avoid the small bias of
        # arithmetic returns over a 60-day window; both annualize the same
        # way to first order.
        log_ret = np.log(close / close.shift(1))
        vol_daily = log_ret.rolling(self.vol_window, min_periods=self.vol_window).std()
        vol_ann = vol_daily * np.sqrt(self.periods_per_year)

        # Per-asset vol scale, shifted for causality. ``replace(0, NaN)``
        # protects against zero-vol artifacts on flat synthetic series in
        # tests — the resulting NaN becomes weight 0 via the later fillna.
        vol_ann_shifted = vol_ann.shift(1).replace(0.0, np.nan)
        vol_scale = (self.target_vol / vol_ann_shifted).clip(lower=0.0, upper=self.max_asset_weight)

        raw = (sign * vol_scale).fillna(0.0)

        # Row normalization so each row sums to ≤ 1.0. If the sum already
        # is ≤ 1 (the common case at 10% per-asset target with N=4 assets),
        # the divisor is 1 and the raw weights pass through; the cash
        # residual fills the gap. Only when many assets simultaneously
        # demand large slots do we shrink proportionally.
        row_sum = raw.sum(axis=1)
        divisor = row_sum.where(row_sum > 1.0, 1.0)
        w = raw.div(divisor, axis=0).fillna(0.0)

        # Rebalance gating. Apply *after* normalization so the held step is
        # a valid weight vector, not an arithmetic average of two re-norms.
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
