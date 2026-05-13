"""TSMOMLong — long-only / cash time-series momentum across a multi-asset basket.

Economic thesis
---------------
Time-series momentum (TSMOM) is the *per-asset* version of trend following:
each instrument is independently long or flat based on the sign of its own
past return. Documented and replicated extensively:

  - Moskowitz, Ooi, Pedersen (2012) "Time Series Momentum", JFE — the
    canonical paper. 58 instruments across equities, FX, bonds and
    commodities; positive 12-month return predicts positive next-month
    return; positive Sharpes for every individual asset class.
  - Hurst, Ooi, Pedersen (2017) "A Century of Evidence on Trend-Following
    Investing" — extends back to 1880, confirms the effect on the
    out-of-sample century 1880-1980.
  - AQR Managed Futures product family (and similar at Man AHL, Winton)
    is essentially industrialized TSMOM with risk-overlay layers.

Why this is *not* a duplicate of existing momentum strategies in this repo
-------------------------------------------------------------------------
The repo already ships several momentum strategies, all *cross-sectional*
(rank-based) or *single-asset rotation*:

  - ``CSMomentum`` / ``TopKMomentumRP`` / ``MomentumTiltedRP`` — at each
    rebalance, rank N assets by their past return, hold the top-K. The
    universe is *always fully invested*; the strategy answers "which
    assets are best right now". No absolute-momentum exit at the basket
    level — if a bear market drags everything down, the top-K still
    eats the loss.
  - ``DualMomentumRotation`` / ``DualMomentumV2`` — single-asset rotation
    (top-1 of basket vs cash), gated by an absolute-momentum filter on
    the *winner only*. Concentrated.

TSMOMLong is structurally distinct: every asset is independently evaluated
against its own trend. Bull-trending assets get an inverse-volatility
weight; bear-trending assets go to *cash*, individually. Aggregate
exposure shrinks naturally when most of the basket is bearish (e.g.,
2022 across both FX and commodities), without any portfolio-level
override. This produces a meaningfully different risk profile from
either rank-based or single-rotation momentum:

  - Diversification: holds many uncorrelated trends simultaneously,
    not concentrated in the top winner.
  - Bear-regime cash discipline: when *all* assets are in downtrends,
    weight sums to zero and the portfolio sits in cash — without
    needing a separate "is the universe in a bear regime?" check.
  - The vol-weighting (each leg sized to ``vol_target / asset_vol``)
    keeps each kept asset contributing ~equally to portfolio vol,
    regardless of asset-class differences in volatility.

Signal construction
-------------------
For each asset independently, at each bar t:

  1. **Trend signal** (causal): sign of the trailing return excluding the
     last ``skip_days`` bars. Standard "12-1" momentum (252 / skip=21):

         mom_t = close[t-skip] / close[t-lookback] - 1

     The skip window is mandatory in equity/FX literature: the most recent
     ~1 month exhibits short-term *reversal*, not trend. Including it
     contaminates the signal.

  2. **Volatility estimate** (causal): trailing realized volatility on
     daily log returns over ``vol_window``, annualized.

  3. **Inverse-vol weight**: for each asset where ``mom_t > 0``,
     unscaled weight is ``vol_target / asset_vol``. Each kept asset
     contributes ~``vol_target`` to portfolio vol assuming zero
     cross-correlation. With non-zero correlation portfolio vol can be
     above or below ``vol_target * sqrt(N_kept)``; the gross-cap below
     bounds it.

  4. **Long-only gross cap**: row-sum of ``vol_target / asset_vol`` over
     the kept set is capped at ``max_gross`` (default 1.0 = spot, no
     leverage). When the trend filter keeps few assets, the kept set
     contributes more aggressively per asset; when it keeps many, the
     basket is gross-bounded and per-asset weights shrink proportionally.

  5. **Rebalance cadence**: weights are recomputed only every
     ``rebalance_days`` bars (default 21 = monthly) and ffilled in
     between. This is the dominant cost-control: daily rebalancing on
     a 10-asset basket can run to 200+ bps/yr in fees alone.

Causality
---------
Every rolling statistic is ``shift(1)``-ed before being read, and the
``PortfolioEngine`` adds one further execution shift. So the weight at
bar t is computed strictly from information available by close of t-1
and is filled at close of t — realistic for a daily-rebalanced FX or
commodity portfolio.

What is intentionally *not* here
--------------------------------
- **Shorting losers.** A full TSMOM implementation goes short bear-trending
  assets too (Moskowitz et al. report long *and* short legs both
  positive-Sharpe). This codebase's ``PortfolioStrategy`` ABC contracts
  long-only weights summing to ≤ 1.0, and FX/spot retail is
  long-or-cash in practice — adding shorts here would require
  framework changes and is out of scope for this strategy.
- **Carry overlay.** Real FX TSMOM funds also collect interest-rate
  differential (carry); this version models *spot* returns only,
  understating PnL but isolating the trend signal.
- **Per-asset vol target.** A more aggressive variant scales each leg
  to the vol target *individually* without a portfolio gross cap. We
  enforce a gross cap because the framework is long-only and we want
  realized-portfolio vol to stay near (not above) ``vol_target``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMOMLong(PortfolioStrategy):
    """Per-asset time-series momentum, long-or-cash, inverse-vol weighted.

    Args:
        lookback_days: trailing window for the momentum return computation.
            Standard 12-month TSMOM = 252 trading days. Shorter (126 / 6M)
            is faster to react; longer is more stable.
        skip_days: number of most-recent bars excluded from the lookback to
            avoid short-term reversal contamination. Standard 21 (~1 month).
            Set to 0 to include the most recent bar (use only for fast
            assets like crypto where reversal at the daily horizon is weak).
        vol_window: trailing window for the per-asset volatility estimate
            (used both for signal vol and for inverse-vol weighting).
            60-90 days is standard; 60 = ~3 months gives a reactive
            estimator without being noisy.
        rebalance_days: weights recomputed every N bars; ffilled in between.
            21 = monthly is the literature default. Set to 1 for daily
            rebalancing (only sensible if costs are negligible).
        vol_target: per-asset annualized vol target (decimal). Each kept
            asset's unscaled weight is ``vol_target / vol_t``. Total
            portfolio gross is then capped at ``max_gross``.
        max_gross: hard upper bound on row-sum of weights. 1.0 = no
            leverage. Setting > 1.0 would require a leveraged portfolio
            engine; the PortfolioEngine here clamps to 1.0 for spot.
        periods_per_year: annualization base for vol. 252 for stocks/FX
            (5 trading days/week), 365 for crypto (24/7).
        assets: optional subset of ``close`` columns to trade. Useful for
            keeping the rest of the panel for benchmarking but excluding
            it from sizing.
    """

    name = "tsmom_long"

    def __init__(
        self,
        lookback_days: int = 252,
        skip_days: int = 21,
        vol_window: int = 63,
        rebalance_days: int = 21,
        vol_target: float = 0.10,
        max_gross: float = 1.0,
        periods_per_year: int = 252,
        assets: list[str] | None = None,
    ) -> None:
        if lookback_days < 20:
            raise ValueError(f"lookback_days must be >= 20, got {lookback_days}")
        if skip_days < 0:
            raise ValueError(f"skip_days must be >= 0, got {skip_days}")
        if skip_days >= lookback_days:
            raise ValueError(f"skip_days ({skip_days}) must be < lookback_days ({lookback_days})")
        if vol_window < 5:
            raise ValueError(f"vol_window must be >= 5, got {vol_window}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if vol_target <= 0:
            raise ValueError(f"vol_target must be > 0, got {vol_target}")
        if max_gross <= 0:
            raise ValueError(f"max_gross must be > 0, got {max_gross}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.lookback_days = int(lookback_days)
        self.skip_days = int(skip_days)
        self.vol_window = int(vol_window)
        self.rebalance_days = int(rebalance_days)
        self.vol_target = float(vol_target)
        self.max_gross = float(max_gross)
        self.periods_per_year = int(periods_per_year)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        sub = close[cols].astype(float)

        # ---- Per-asset trailing 12-1 momentum (causal via shift) ----
        # mom_t = close[t-skip] / close[t-lookback] - 1, then shift(1) so
        # the value at row t is decided by t-1's information set.
        skip = self.skip_days
        lookback = self.lookback_days
        recent = sub.shift(skip) if skip > 0 else sub
        past = sub.shift(lookback)
        mom = (recent / past - 1.0).shift(1)
        bull = (mom > 0).astype(float)
        # NaN entries (insufficient history) get bull=0.
        bull = bull.where(mom.notna(), 0.0)

        # ---- Per-asset trailing volatility (causal) ----
        # Use simple pct-change std for compatibility with the existing
        # apply_vol_target / inverse-vol convention used elsewhere in repo.
        rets = sub.pct_change()
        vol_daily = rets.rolling(self.vol_window, min_periods=self.vol_window).std()
        vol_ann = (vol_daily * np.sqrt(self.periods_per_year)).shift(1)
        # Avoid div-by-zero / NaN.
        inv_vol = self.vol_target / vol_ann.replace(0.0, np.nan)
        inv_vol = inv_vol.where(np.isfinite(inv_vol), 0.0)

        # ---- Combine: bull-trending assets get inverse-vol weight, others 0
        w_raw = inv_vol * bull
        w_raw = w_raw.fillna(0.0)

        # ---- Long-only gross cap: scale row down if sum exceeds max_gross.
        row_sum = w_raw.sum(axis=1)
        scale = (self.max_gross / row_sum).clip(upper=1.0)
        # Where row_sum == 0, scale is +inf; clip to 1.0 keeps weights at 0.
        scale = scale.where(np.isfinite(scale), 1.0)
        w = w_raw.mul(scale, axis=0)

        # ---- Rebalance cadence: hold weights constant between rebalances.
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            mask = pd.Series(rebal_mask, index=w.index)
            w = w.where(mask, other=np.nan).ffill().fillna(0.0)

        # Re-insert zeroed columns for any non-traded assets so the output
        # shape matches the caller's panel (PortfolioEngine requires this).
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)
        return w
