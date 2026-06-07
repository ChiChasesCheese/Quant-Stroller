"""TSMomentum — multi-horizon time-series momentum with per-asset vol targeting.

Economic thesis
---------------
Moskowitz-Ooi-Pedersen (2012), "Time Series Momentum" (JFE 104). The sign of
an asset's *own* trailing return has positive predictive value for its
forward return across roughly 60 instruments and four centuries (extended
back via Hurst-Ooi-Pedersen 2017 to 1880). The effect is documented in
equities, bond futures, FX, and commodities — empirically the most robust
single anomaly in the academic literature after equity risk premium itself.

The two ingredients are stable across asset classes:

  1. ``sign(r_t-k:t)`` predicts ``sign(r_t:t+k)`` with a small positive
     edge (typically 1-3% per year per instrument).
  2. The edge is *idiosyncratic* — each asset's signal is weakly correlated
     with others — so equal-risk pooling across N assets multiplies the
     ex-ante Sharpe by ~sqrt(N) (modulo cross-asset correlation).

Relation to what is already in the repo
---------------------------------------
The repository ships eight portfolio strategies built around momentum
or risk parity. ``TSMomentum`` is differentiated on three axes:

  - ``cs_momentum`` / ``topk_momentum_rp`` rank assets *against each other*
    and pick the top-K. They are CROSS-sectional. TSMomentum is per-asset:
    every asset is judged against its own history.
  - ``trend_following`` uses Donchian-channel breakouts (event-driven).
    TSMomentum uses the SIGN of trailing return (state-driven), which
    fires more often and stays in positions through deeper pullbacks.
  - ``dual_momentum`` / ``dual_momentum_v2`` collapse to a single (or top-K)
    winner each month. TSMomentum keeps independent exposure to every
    asset whose own trend is up.
  - ``risk_parity`` / ``universal_rp`` / ``momentum_tilted_rp`` use
    inverse-vol weights with no per-asset directional gate. TSMomentum
    explicitly zeroes an asset when its own trailing return is negative.

The combination -- sign-of-own-return times multi-horizon ensemble times
per-asset vol target -- is the AQR Style Premia / Lim-Wang-Yao (2019)
recipe and is absent from the repo's strategy lineup.

Signal construction
-------------------
For each asset and each lookback k in ``lookbacks``:

    s_k(t) = sign( close(t-1) / close(t-1-k) - 1 )

The ``shift(1)`` is mandatory — today's close cannot be in its own
backward window. ``sign(0) = 0`` by convention.

Ensemble score:

    score(t) = mean_k s_k(t)            # in [-1, 1]

Long-only translation:

    long_score(t) = max(score(t), 0)    # in [0, 1]

Per-asset vol-target sizing
---------------------------
Realized vol (Moskowitz-Ooi-Pedersen used EWMA; we use rolling stdev for
simplicity and to stay aligned with the rest of the repo):

    sigma_i(t) = std_w(returns)_{t-1} * sqrt(periods_per_year)

Target-vol weight per asset:

    w_raw_i(t) = long_score_i(t) * target_vol_per_asset / sigma_i(t)

Each asset's weight is capped at ``max_weight_per_asset``. The total
portfolio is then normalized so its sum never exceeds 1.0 (long-only,
no leverage):

    w_i(t) = w_raw_i(t)
             · min(1, 1 / Σ_j w_raw_j(t))
             · 1[w_raw_i(t) ≤ max_weight_per_asset]   (applied per-asset first)

When all scores are zero (no asset is in a positive trend ensemble), the
portfolio is entirely in cash.

Rebalance cadence
-----------------
Monthly (``rebalance_days=21``). Weights are recomputed every bar but
acted upon every ``rebalance_days`` bars — the engine ffills between
rebalance dates. Daily turnover would dominate transaction costs on a
strategy whose Sharpe per asset is sub-1.

What this is intentionally NOT
------------------------------
- ``shift(1)`` is on the **rolling stats**, not on the score. The portfolio
  engine adds its own ``shift(1)`` at execution time. This means an asset
  whose return turns positive at the close of bar t will be bought at the
  close of bar t+1 — strictly causal.
- We do **not** short. ``PortfolioStrategy`` is long-only; a long/short
  variant would need a new engine. Shorting halves the OOS Sharpe in
  Moskowitz-Ooi-Pedersen's own table 3 for equities (most of the alpha
  is on the long side anyway in equity / FX universes).
- We do **not** apply a portfolio-level vol target. The per-asset vol
  target already controls each leg's contribution. Wrapping this in
  ``apply_vol_target`` would double-throttle — the layer is available
  separately if the caller wants it.
- The 252-day vol window in Moskowitz-Ooi-Pedersen is replaced with a
  60-day window. The shorter window adapts faster to regime shifts
  (the 2020 March collapse is the canonical test); the longer window
  is steadier. 60 is the ~AQR Style Premia institutional default.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def _sign_of_return(close: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """Sign of trailing ``lookback``-bar return, computed causally.

    Uses ``close.shift(1)`` so the most recent bar visible in the window
    is t-1, not t. The portfolio engine adds a second ``shift(1)`` at
    execution time, so the realized fill is at t+1 vs the bar whose
    close drove the sign.
    """
    past = close.shift(1)
    ret = past.pct_change(lookback)
    sgn = np.sign(ret)
    return sgn.astype(float)


class TSMomentum(PortfolioStrategy):
    """Per-asset multi-horizon time-series momentum with vol targeting.

    Args:
        lookbacks: tuple of return-window lengths (bars). The default
            (21, 63, 252) is one month / one quarter / one year and tracks
            Moskowitz-Ooi-Pedersen 2012's horizons. The three numbers were
            fixed in the literature ~15 years ago and are not tuned here.
        vol_window: bars used for the per-asset realized-vol estimate.
            60 is the AQR Style Premia default; long enough to be stable,
            short enough to react to regime breaks within a few weeks.
        target_vol_per_asset: annualized vol contribution targeted per
            asset. 0.10 gives each long leg a 10%-vol exposure; with five
            assets fully on, gross portfolio vol is ~10-15% (less than
            sum because of imperfect correlation). Calibrated to keep
            net long ≤1.0 in normal regimes.
        max_weight_per_asset: cap on any single asset's weight. Prevents
            a single low-vol asset (e.g. a stablecoin or a bond proxy)
            from absorbing the whole portfolio when its vol collapses.
        rebalance_days: bars between rebalances. 21 ≈ one trading month.
            Daily rebalance is feasible but pays 4-7x more in fees on the
            same gross turnover.
        periods_per_year: annualization base. 252 for equity / FX daily,
            365 for crypto daily (24/7 market).
        assets: optional subset of close columns to consider. None = all.

    Notes:
        Total portfolio weight is capped at 1.0 (long-only, no leverage).
        When the per-asset weights sum to > 1.0, every weight is scaled
        down proportionally. When the sum is ≤ 1.0, the residual stays
        in cash — this is the desired "step out in bear regimes" behavior.
    """

    name = "ts_momentum"

    def __init__(
        self,
        lookbacks: tuple[int, ...] = (21, 63, 252),
        vol_window: int = 60,
        target_vol_per_asset: float = 0.10,
        max_weight_per_asset: float = 0.50,
        rebalance_days: int = 21,
        periods_per_year: int = 252,
        assets: list[str] | None = None,
    ) -> None:
        if not lookbacks:
            raise ValueError("lookbacks must contain at least one window")
        if any(lb < 2 for lb in lookbacks):
            raise ValueError(f"every lookback must be >= 2, got {lookbacks}")
        if vol_window < 5:
            raise ValueError(f"vol_window too small: {vol_window}")
        if target_vol_per_asset <= 0:
            raise ValueError(f"target_vol_per_asset must be > 0, got {target_vol_per_asset}")
        if not 0 < max_weight_per_asset <= 1.0:
            raise ValueError(f"max_weight_per_asset must be in (0, 1], got {max_weight_per_asset}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.lookbacks = tuple(int(lb) for lb in lookbacks)
        self.vol_window = int(vol_window)
        self.target_vol_per_asset = float(target_vol_per_asset)
        self.max_weight_per_asset = float(max_weight_per_asset)
        self.rebalance_days = int(rebalance_days)
        self.periods_per_year = int(periods_per_year)
        self.assets = assets

    def _ensemble_score(self, close: pd.DataFrame) -> pd.DataFrame:
        """Average sign-of-return across the configured lookbacks."""
        signs = [_sign_of_return(close, lb) for lb in self.lookbacks]
        # Stack along a new axis and mean-reduce. Skipna preserves the
        # "only horizons whose history is available contribute" semantics:
        # in the early sample, only the 21-day sign exists; once the 252-day
        # window fills, all three contribute equally.
        stacked = pd.concat(signs, axis=0, keys=range(len(signs)))
        score = stacked.groupby(level=1, sort=False).mean()
        # Restore the original index order.
        score = score.reindex(close.index)
        return score

    def _per_asset_vol(self, close: pd.DataFrame) -> pd.DataFrame:
        """Trailing annualized realized vol per asset, lagged by one bar."""
        rets = close.pct_change()
        vol_daily = rets.rolling(self.vol_window, min_periods=self.vol_window).std()
        vol_ann = vol_daily.shift(1) * np.sqrt(self.periods_per_year)
        return vol_ann

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        if not cols:
            return pd.DataFrame(0.0, index=close.index, columns=close.columns)
        sub = close[cols]

        # ---- 1. Multi-horizon sign ensemble (in [-1, 1], NaN early) ----
        score = self._ensemble_score(sub)
        long_score = score.clip(lower=0.0).fillna(0.0)

        # ---- 2. Per-asset realized vol (annualized, lagged) ----
        vol_ann = self._per_asset_vol(sub)

        # ---- 3. Per-asset vol-target sizing ----
        # w_raw_i = score_i * target_vol / sigma_i. Vol of 0 (constant
        # asset) → division would explode → leave as NaN, treated as 0
        # downstream.
        safe_vol = vol_ann.replace(0.0, np.nan)
        w_raw = long_score * (self.target_vol_per_asset / safe_vol)
        w_raw = w_raw.fillna(0.0).clip(lower=0.0)

        # ---- 4. Per-asset cap ----
        w_capped = w_raw.clip(upper=self.max_weight_per_asset)

        # ---- 5. Portfolio-level long-only normalization ----
        # If the sum of per-asset weights exceeds 1.0, scale down
        # proportionally. If <= 1.0, leave residual in cash (long-only,
        # no leverage). NB: this preserves the *relative* sizing across
        # assets, which is what risk-parity-style construction wants.
        row_sum = w_capped.sum(axis=1)
        scale = np.minimum(1.0, 1.0 / row_sum.replace(0.0, np.nan))
        scale = scale.fillna(0.0)
        w = w_capped.multiply(scale, axis=0)

        # ---- 6. Rebalance cadence ----
        # Hold weights flat between rebalance dates. The first rebalance
        # fires at bar index 0 (the cold start; weights there are all
        # NaN / 0 anyway because rolling stats need history).
        if self.rebalance_days > 1:
            rebal_mask = (np.arange(len(w)) % self.rebalance_days) == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # ---- 7. Align back to the caller's full column set ----
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)
        return w
