"""Time-Series Momentum (TSMOM), long-only, vol-targeted, multi-asset.

Economic thesis
---------------
For each asset taken in isolation, the sign of its trailing N-period excess
return predicts the sign of its next-period return. This is *time-series*
momentum — distinct from *cross-sectional* momentum, which is a rank against
peers — and was documented across four centuries and a dozen asset classes by
Moskowitz, Ooi & Pedersen (2012, "Time Series Momentum", J. Financial
Economics 104(2)). The mechanism is two-stage: behavioural under-reaction to
information at short horizons (1-12 months) followed by herding-driven over-
extension, which then reverses at longer horizons (>2 years). Sizing each
asset by the inverse of its realized volatility so that every leg contributes
the same ex-ante risk is the canonical AQR-style implementation; it makes the
strategy approximately self-stabilizing across regimes — when an asset gets
choppier the strategy automatically allocates less to it.

Why this is distinct from existing repo strategies
--------------------------------------------------
The repository already ships ten portfolio strategies. The closest neighbours
to TSMOM are:

  - ``trend_following.py`` — single-asset *event-driven* Donchian breakouts.
    State machine fires entries on N-day-high crossings and exits on M-day-
    low crossings. Position is binary (long or flat) and equal-weighted
    across the currently-long set. **No vol scaling; no sign of trailing
    return; no continuous-state holding.**

  - ``cs_momentum.py`` — *cross-sectional* ranking: at every bar, the
    top-K assets by trailing return get equal weight. **Each asset's weight
    depends on its position in a cross-section, not on its own past
    return's sign.** A trending universe where all assets are up still
    picks just the top K.

  - ``dual_momentum.py`` / ``dual_momentum_v2.py`` — Antonacci-style
    relative + absolute filter on a small fixed sleeve, then equal weight.

  - ``momentum_tilted_rp.py`` / ``topk_momentum_rp.py`` — risk-parity
    base weights, momentum used only as a tilt or filter.

TSMOM as implemented here uses none of these mechanics:

  - **Signal**: ``sign(close[t] / close[t-lookback] - 1)`` — pure own-history
    direction, not a ranking, not a level breakout.
  - **Sizing**: per-asset position ∝ 1 / realized_vol, clipped to 1.0
    (long-only, no leverage). Each asset contributes ~``vol_target`` ex-ante
    annualized vol when in a long position.
  - **Combination**: total exposure capped at 1.0; if multiple assets fire
    long simultaneously and their inv-vol-weighted sum > 1, weights are
    proportionally scaled down (preserving the inv-vol relative tilt).

The canonical paper is signed (long *and* short) and unconstrained in
leverage. This implementation is long-only (no leverage, no shorting) so it
fits the ``PortfolioStrategy`` contract and is implementable in spot
brokers. The cost of that constraint is documented in the research note:
the strategy can never short a downtrending asset, so its contribution in
deep bear regimes is *cash*, not negative exposure. Diversification value
is exactly the reason this matters — when momentum strategies bleed in
chop, TSMOM gradually goes to cash by virtue of all asset signals turning
negative.

Implementation details
----------------------
- **Causality**: ``pct_change(lookback)`` at bar ``t`` uses ``close[t]`` and
  ``close[t-lookback]``; both are available by end of bar ``t``. The
  ``PortfolioEngine`` shifts weights by 1 bar before execution, so trades
  fill at ``t+1`` close. Strictly causal. (Same discipline as ``cs_momentum``.)
- **Rebalance gating**: signal is recomputed each bar but only acted on
  every ``rebalance_period`` bars; in-between bars carry the prior weight.
  Monthly (~21 bars) is the literature default for daily TSMOM and the cost
  of daily rebalance through 12 bps of round-trip fees is ~3-4 Sharpe
  points of pure friction.
- **Eligibility**: an asset is excluded until its rolling vol has
  ``vol_lookback`` valid observations and it has ``min_history`` total
  observations. Avoids spurious signals on just-listed series.
- **Long-only renormalization**: when the inv-vol-weighted long set sums to
  more than 1.0, all assets are scaled by ``1 / row_sum``. This preserves
  the inv-vol *relative* tilt between simultaneously-long assets while
  enforcing the no-leverage constraint.

What is intentionally not here
------------------------------
- **Short side.** Spot equity / spot crypto / spot FX brokers don't borrow
  cheaply; adding the short side doubles gross exposure without doubling
  risk-adjusted return in those venues. To add shorts, drop the
  ``long_signal = (ret_lb > 0)`` mask and let the sign through, then
  rework the renormalization.
- **Risk-regime overlay.** Some papers (Hurst-Ooi-Pedersen 2017) gate
  TSMOM entries on a macro vol filter. Adding it bakes in a 2008-like
  drawdown assumption that may not transfer. We keep the canonical form
  here and treat the macro filter as a wrapper concern.
- **Signal smoothing / EMA-of-sign.** The plain sign of the trailing
  return is canonical (AQR 2014, Moskowitz et al. 2012). Smoothing
  reduces turnover at the cost of slower reaction; we use
  ``rebalance_period`` for turnover damping instead.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMomentum(PortfolioStrategy):
    """Long-only, vol-targeted time-series momentum (Moskowitz-Ooi-Pedersen 2012)."""

    name = "ts_momentum"

    def __init__(
        self,
        lookback: int = 63,
        vol_lookback: int = 63,
        vol_target: float = 0.10,
        rebalance_period: int = 21,
        periods_per_year: int = 252,
        min_history: int = 63,
    ) -> None:
        """
        Args:
            lookback: bars used to compute the trailing return whose *sign*
                drives the long/flat signal. Literature canonical values
                are 21 (1-month), 63 (3-month), 126 (6-month), 252 (12-month).
                Shorter = faster but noisier; longer = smoother but lags
                regime turns.
            vol_lookback: bars used to estimate realized vol for inverse-vol
                sizing. 63 (3-month) is a good compromise between noise and
                lag in daily data.
            vol_target: annualized volatility budget per asset before the
                long-only sum cap, expressed as a decimal (0.10 = 10%).
                Per-asset raw weight = ``vol_target / realized_vol``, clipped
                at 1.0. When ``vol_target == realized_vol``, weight = 1.0.
            rebalance_period: bars between rebalances. Default 21 (monthly).
                Daily rebalance (=1) bleeds turnover; quarterly (=63) lags
                regime turns. Monthly is the literature default.
            periods_per_year: annualization base for vol. 252 for equity /
                FX, 365 for crypto (24/7 markets).
            min_history: minimum valid observations before an asset is
                eligible for any weight. Filters out just-listed assets
                whose early-life vol estimate is meaningless.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if vol_lookback < 2:
            raise ValueError(f"vol_lookback must be >= 2, got {vol_lookback}")
        if vol_target <= 0:
            raise ValueError(f"vol_target must be > 0, got {vol_target}")
        if rebalance_period < 1:
            raise ValueError(f"rebalance_period must be >= 1, got {rebalance_period}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if min_history < 2:
            raise ValueError(f"min_history must be >= 2, got {min_history}")
        self.lookback = int(lookback)
        self.vol_lookback = int(vol_lookback)
        self.vol_target = float(vol_target)
        self.rebalance_period = int(rebalance_period)
        self.periods_per_year = int(periods_per_year)
        self.min_history = int(min_history)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # ---- 1) Sign signal from trailing return. Causal: pct_change(N)[t]
        # uses close[t] and close[t-N], both known at end of bar t.
        ret_lb = close.pct_change(self.lookback)
        long_signal = (ret_lb > 0).astype(float).fillna(0.0)

        # ---- 2) Realized volatility for inverse-vol sizing. annualized
        # stdev of daily returns over vol_lookback bars, also causal.
        daily_ret = close.pct_change()
        vol = daily_ret.rolling(self.vol_lookback, min_periods=self.vol_lookback).std(
            ddof=0
        ) * np.sqrt(self.periods_per_year)

        # ---- 3) Per-asset raw weight = vol_target / vol, clipped at 1.0
        # (cap enforces "no single asset can be > 100% of portfolio"; the
        # long-only sum cap below enforces "no total leverage"). Where vol
        # is NaN or 0 the weight is 0 — asset has no defined risk yet.
        raw_size = (self.vol_target / vol).where(vol > 0, other=0.0)
        raw_size = raw_size.clip(upper=1.0).fillna(0.0)

        # ---- 4) Combine sign signal with inv-vol size.
        w = raw_size * long_signal

        # ---- 5) Eligibility: asset must have ``min_history`` valid closes.
        # cumcount of non-NaN closes per column gives a strictly causal
        # eligibility flag.
        valid_count = close.notna().astype(int).cumsum()
        eligible = valid_count >= self.min_history
        w = w.where(eligible, other=0.0)

        # ---- 6) Long-only sum cap. If the inv-vol weights sum to > 1.0,
        # scale them proportionally so the total is exactly 1.0. This
        # preserves the *relative* inv-vol tilt between simultaneously-long
        # assets — a low-vol asset still gets more weight than a high-vol
        # one when both fire long, just compressed.
        row_sum = w.sum(axis=1)
        over = row_sum > 1.0
        if over.any():
            scale = pd.Series(1.0, index=w.index)
            scale.loc[over] = 1.0 / row_sum.loc[over]
            w = w.mul(scale, axis=0)

        # ---- 7) Rebalance cadence. Signal is recomputed every bar but only
        # acted on every rebalance_period bars (others carry the prior
        # weight). The first rebalance is at bar 0 — the offset is
        # irrelevant for equity calc because the engine shifts weights by
        # one bar anyway.
        if self.rebalance_period > 1:
            mask = np.arange(len(w)) % self.rebalance_period == 0
            w_gated = w.where(pd.Series(mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
