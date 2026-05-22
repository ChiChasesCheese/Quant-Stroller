"""Time-Series Momentum (TSMOM) — Moskowitz-Ooi-Pedersen 2012, long-only.

Economic thesis
---------------
At horizons of one to twelve months, an asset's own past return predicts its
own future return: trends in own-asset returns persist. This is *time-series*
momentum, distinct from cross-sectional momentum (which is about how an
asset's return ranks against others). The seminal reference is

    Moskowitz, Ooi & Pedersen (2012). "Time Series Momentum."
    Journal of Financial Economics, 104(2): 228-250.

documenting the effect across 58 liquid futures contracts in equities,
bonds, commodities, and currencies, going back to 1903 where data permit.
The same effect has been replicated by Hurst-Ooi-Pedersen (2017) on
137 years of data ("A Century of Evidence on Trend-Following Investing")
and is the bedrock of managed-futures strategies at AQR, Winton, Man AHL,
and Aspect Capital.

The signal is the **sign** of the trailing N-month return. The position is
scaled inversely to recent realized volatility — so a stronger trend with
low vol gets more capital than the same trend with high vol. This vol
scaling is the *defining* innovation of MOP over classic moving-average
crossover or Donchian breakout systems: it makes the strategy's risk
contribution roughly constant through different vol regimes instead of
ballooning during crises.

Where this fits in this repo
----------------------------
The existing strategy set already contains four trend/momentum tools:

  - ``SmaCrossover``: event-driven 2-MA cross. Binary state, no vol scaling.
  - ``TrendFollowing``: Donchian N-day high breakout (Turtle). Binary.
  - ``DualMomentum*``: cross-sectional rotation across a basket. Uses
    relative ranks, not own-asset sign.
  - ``MomentumTiltedRP`` / ``TopKMomentumRP``: tilt or top-K cuts inside
    an inverse-vol portfolio.

What is missing is the **single-asset, vol-scaled, sign-of-return** form —
the canonical MOP signal. It complements the existing set because:

  1. It uses the absolute sign of the past return (vs zero), not a moving-
     average crossover or N-day high — different signal generation.
  2. Position size is *continuously* scaled by realized vol — not a binary
     long/flat state. This both reduces realized portfolio vol and means
     the strategy will hold smaller positions during high-vol regimes
     even when the trend signal is positive.
  3. The economic source of the alpha — underreaction at multi-month
     horizons + investor behavioural biases (anchoring, slow news
     diffusion) — is well-documented and orthogonal to the mean-
     reversion alpha captured by ``BBReversion``.

Construction
------------
For each asset in the input panel, at each bar t:

    R_t       = close[t - skip] / close[t - lookback] - 1
    sign_t    = max(sign(R_t), 0)                       # long-only
    rv_t      = realized_vol(log returns, vol_window)   # ann.
    scale_t   = clip(target_vol / rv_t, 0, max_leverage)
    w_t (asset i) = sign_t * scale_t / N_active_t

where ``N_active_t`` is the count of assets in the panel that have a non-
NaN signal at bar t (equal-risk allocation across active long signals).
If no asset has a positive signal, the portfolio is 100% cash.

Long-only restriction
---------------------
The PortfolioStrategy contract forbids leverage and short positions
(weights in ``[0, 1]`` per row, sum ``≤ 1``). We follow it by:

  - Dropping the ``sign = -1`` half of the signal: when 12-1 momentum
    is negative on asset i, weight on i is zero (cash). The long-only
    half retains most of the MOP edge in equities and FX; the short
    side primarily kicks in during persistent bears (2008, 2022) and
    can be re-introduced once a short-enabled engine exists.
  - Capping ``scale_t`` at ``max_leverage = 1.0``. Setting it higher
    would express MOP's "lever up in calm markets" feature but breaks
    the spot-only assumption.

What this is NOT
----------------
- Cross-sectional momentum (use ``cs_momentum`` / ``topk_momentum_rp``).
- A Donchian breakout (use ``trend_following``).
- A short-horizon reversal (use ``bb_reversion``).
- A multi-lookback ensemble (the lookback is fixed at the literature
  standard 252-21 = 12-1; choosing among 3/6/12 is what ``DualMomentumV2``
  does at the *selection* layer, not as a signal smoother).

Why the parameters are not tuned to backtest
--------------------------------------------
- ``lookback=252`` (12 months) and ``skip=21`` (1 month) are the
  Jegadeesh-Titman 1993 / Moskowitz-Ooi-Pedersen 2012 values, fixed
  three decades ago, never re-fitted in this repository.
- ``vol_window=60`` is the AQR / Winton institutional standard for daily
  vol estimation (Hurst-Ooi-Pedersen 2017 Table II).
- ``target_vol=0.15`` matches the median equity-fund target reported by
  Cliff Asness; we test stability across {0.10, 0.15, 0.20}.
- ``max_leverage=1.0`` is forced by the long-only / spot-only contract,
  not a tunable.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TimeSeriesMomentum(PortfolioStrategy):
    """Long-only, vol-scaled time-series momentum (Moskowitz-Ooi-Pedersen 2012).

    For a single-asset panel this is the textbook single-asset TSMOM:
    weight is the long-only sign of the past 12-1 return, scaled by
    ``target_vol / realized_vol`` and capped at ``max_leverage``.

    For multi-asset panels, each asset is signed and vol-scaled
    independently, then weights are equal-risk allocated across the
    currently *long-signal* subset (signal > 0). Assets with NaN signal
    (insufficient history) or non-positive signal receive zero weight.

    Args:
        lookback: total trailing window in bars over which the cumulative
            return is measured. Default 252 (≈ 12 months) per MOP 2012.
        skip: number of most-recent bars excluded from the cumulative
            return — the Jegadeesh-Titman "skip the last month" convention
            to avoid contaminating the momentum signal with short-horizon
            reversal. Default 21 (≈ 1 month). Must be ``< lookback``.
        vol_window: trailing window for the realized-vol estimator (days).
            Default 60 — AQR institutional standard. Set ``None`` to
            disable position vol-scaling and run the binary long/flat
            version (equivalent to a 12-1 absolute momentum filter).
        target_vol: annualized vol target for the position scaler. Only
            used when ``vol_window`` is not None. Default 0.15.
        max_leverage: ceiling on the per-asset position scaler. Default
            1.0 (spot-only). Set higher to express MOP's "scale up in calm
            markets" feature when a margin engine is available.
        periods_per_year: 252 for equities / FX daily, 365 for crypto.
        rebalance_days: hold weights for this many bars before recomputing.
            Default 1 = daily rebalance. Setting to 21 → monthly rebalance,
            matching MOP's original cadence and cutting turnover ~20x.
        assets: optional column subset of the input panel. If ``None``
            (default) all columns are traded.
    """

    name = "tsmom"

    def __init__(
        self,
        lookback: int = 252,
        skip: int = 21,
        vol_window: int | None = 60,
        target_vol: float = 0.15,
        max_leverage: float = 1.0,
        periods_per_year: int = 252,
        rebalance_days: int = 1,
        assets: list[str] | None = None,
    ) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if skip < 0:
            raise ValueError(f"skip must be >= 0, got {skip}")
        if skip >= lookback:
            raise ValueError(f"skip ({skip}) must be < lookback ({lookback})")
        if vol_window is not None and vol_window < 5:
            raise ValueError(f"vol_window must be >= 5 or None, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if max_leverage <= 0:
            raise ValueError(f"max_leverage must be > 0, got {max_leverage}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        self.lookback = int(lookback)
        self.skip = int(skip)
        self.vol_window = int(vol_window) if vol_window is not None else None
        self.target_vol = float(target_vol)
        self.max_leverage = float(max_leverage)
        self.periods_per_year = int(periods_per_year)
        self.rebalance_days = int(rebalance_days)
        self.assets = assets
        suffix = "" if vol_window is not None else "_nvs"
        self.name = f"tsmom_{lookback}_{skip}_v{self.vol_window or 0}_t{target_vol:g}{suffix}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        if not cols:
            return pd.DataFrame(0.0, index=close.index, columns=close.columns)
        sub = close[cols].astype(float)

        # ---- Signal: long-only sign of 12-1 cumulative return ----
        past = sub.shift(self.lookback)
        recent = sub.shift(self.skip) if self.skip > 0 else sub
        ret = recent / past - 1.0
        # max(sign, 0): long when momentum positive, flat otherwise.
        signal = (ret > 0).astype(float).where(ret.notna(), other=np.nan)

        # ---- Position size: vol-scaled (per-asset) ----
        if self.vol_window is not None:
            logret = np.log(sub / sub.shift(1))
            rv = logret.rolling(self.vol_window).std() * np.sqrt(self.periods_per_year)
            # Use t-1's vol estimate (shift) so size at t uses only info < t.
            rv_lag = rv.shift(1)
            scale = (self.target_vol / rv_lag).clip(upper=self.max_leverage)
            # Float realized vol can be exactly zero on flat segments; treat
            # as "no info, do not size".
            scale = scale.where(rv_lag > 0, other=np.nan).clip(lower=0.0)
        else:
            scale = pd.DataFrame(1.0, index=sub.index, columns=sub.columns)

        per_asset_w = signal.fillna(0.0) * scale.fillna(0.0)

        # ---- Equal-risk across active LONG assets ----
        # MOP's multi-asset framework gives each leg equal risk; with our
        # per-asset vol scaling already in place, "equal-risk" reduces to
        # equal-weighting across the subset of assets currently long.
        active = (per_asset_w > 0).sum(axis=1).replace(0, np.nan)
        weights = per_asset_w.div(active, axis=0).fillna(0.0)

        # ---- Cap row sum at max_leverage to enforce no-leverage at
        # portfolio level. Per-asset cap is already enforced by ``scale``;
        # this catches the degenerate single-asset case where the scale
        # term + signal can be > 1 if max_leverage > 1.
        row_sum = weights.sum(axis=1)
        over = row_sum > self.max_leverage
        if over.any():
            shrink = (self.max_leverage / row_sum).where(over, other=1.0)
            weights = weights.multiply(shrink, axis=0)

        # ---- Rebalance cadence: hold weights for `rebalance_days` bars ----
        if self.rebalance_days > 1:
            rebal_mask = pd.Series(
                np.arange(len(weights)) % self.rebalance_days == 0,
                index=weights.index,
            )
            weights = weights.where(rebal_mask, other=np.nan).ffill().fillna(0.0)

        # Re-insert zero columns for any assets in the original panel that
        # were not in our selected subset, so the engine's shape contract
        # is honored.
        if list(weights.columns) != list(close.columns):
            weights = weights.reindex(columns=close.columns, fill_value=0.0)
        return weights
