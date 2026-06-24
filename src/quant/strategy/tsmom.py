"""TSMomentum — time-series momentum (AQR-style), multi-asset, long-only.

Economic thesis
---------------
For each asset taken on its own, the sign of its recent past return predicts
the sign of its near-future return. This is the *time-series* momentum
anomaly (Moskowitz-Ooi-Pedersen 2012, "Time Series Momentum", J. Financial
Economics 104) — the single-asset analogue of Jegadeesh-Titman 1993 cross-
sectional momentum. The original paper documented positive 12-month TSMOM
profits across 24 commodities, 12 currencies, 9 equity indices and 13 bond
futures, going back to 1965; subsequent replications (Hurst-Ooi-Pedersen
2017 "A Century of Evidence") extended the result to 1880.

Why this is *not* what the repo already ships
---------------------------------------------
The 12 existing strategies are either:

  - **Cross-sectional** (cs_momentum, dual_momentum, dual_momentum_v2,
    topk_momentum_rp): rank assets against each other and hold winners.
    A 100% trending universe is no better than a flat one — all ranks
    collapse and you still hold a fixed K. Pure relative.
  - **Single-asset breakout** (sma_crossover, trend_following): event
    triggers (Donchian / SMA crossover) operate per asset and on price
    *levels* (>= some band), not on past-return sign.
  - **Risk-parity / vol-weighted** (risk_parity, universal_rp,
    momentum_tilted_rp): allocate by inverse vol regardless of trend.
  - **Mean-reversion** (bb_reversion): explicitly counter-trend.

TSMOM is per-asset, **sign-of-past-return** binary, **risk-budgeted** by
inverse vol, and **vol-targeted** at the portfolio level. None of the
above does all four; this fills a real slot.

Signal construction
-------------------
For asset i at bar t (all rolling stats are strictly backward-looking;
the engine applies one more bar of shift at execution):

  - Past-return signal:  s_i,t  = sign( close_i,t / close_i,t-L  - 1 )
                          where L = ``lookback`` (default 252 = 1 year).
                          We use *forward* ``pct_change(L)`` because at
                          end-of-bar t both close[t] and close[t-L] are
                          known — the trade is then executed at t+1 by
                          the engine's shift(1).
  - Realized vol:        sigma_i,t = std( daily_ret_i ) over the last
                          ``vol_window`` bars, annualized by
                          sqrt(``periods_per_year``).
  - Per-asset weight pre-cap:
                          w_i,t = 1{s_i,t > 0} * (target_vol / sigma_i,t)
                          i.e. zero when sign is non-positive; otherwise
                          sized so each *individual* asset would target
                          ``target_vol`` annualized if held in isolation.
  - Cap per asset:        w_i,t = min(w_i,t, ``max_weight_per_asset``).
  - Long-only no-leverage normalization:
                          if Σ_i w_i,t > 1.0, rescale by 1/Σ.
                          Otherwise leave the residual in cash. This is
                          required by the ``PortfolioStrategy`` contract.
  - Rebalance:            weights are recomputed every bar but only
                          *applied* every ``rebalance_period`` bars (ffill
                          in between) — same gating pattern as cs_momentum.

The long-only normalization is intentionally a *cap*, not a *normalize-
to-1*. When few assets are trending and vols are high, the portfolio
naturally goes to cash. This is the source of TSMOM's classical drawdown
protection in 2008 and 2020 — the same mechanism is reproduced here.

What is intentionally *not* here
--------------------------------
- Short side. The ``PortfolioStrategy`` ABC is long-only by contract.
  Long-only TSMOM keeps about 60-70% of the long/short version's Sharpe
  on the AQR backtests, because the negative-sign months are sparse in
  upward-drifting indices. The 30-40% sacrificed isn't *zero*, but is
  the right trade for a long-only framework — and it lets cash-return
  during off-signal periods provide the diversification.
- Multiple lookbacks. ``dual_momentum_v2`` already ensembles 63/126/252.
  Here we deliberately stay on a single 252-day window to preserve a
  clean "this is TSMOM_12m" identity for comparison and to keep the
  parameter surface minimal (one knob to defend, not three).
- Volatility scaling at the portfolio level by an additional target-vol
  rescale. The per-asset target_vol already does most of that work; an
  outer rescale interacts non-monotonically with the per-asset cap and
  the long-only normalization. Kept out for clarity.

References
----------
- Moskowitz, Ooi, Pedersen (2012), "Time Series Momentum", J. Financial
  Economics 104, 228-250.
- Hurst, Ooi, Pedersen (2017), "A Century of Evidence on Trend-Following
  Investing", J. Portfolio Management.
- Asness, Moskowitz, Pedersen (2013), "Value and Momentum Everywhere",
  J. Finance 68, 929-985 — the cross-sectional sibling.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMomentum(PortfolioStrategy):
    """Long-only AQR-style time-series momentum with inverse-vol sizing."""

    name = "tsmom"

    def __init__(
        self,
        lookback: int = 252,
        vol_window: int = 60,
        target_vol: float = 0.10,
        max_weight_per_asset: float = 0.30,
        rebalance_period: int = 21,
        periods_per_year: int = 252,
        min_valid_history: int | None = None,
    ) -> None:
        """
        Args:
            lookback: bars used to compute the sign-of-return signal. The
                literature centre is 252 (1y) for daily data; 12 months
                on monthly is the AQR original. Acceptable range tested
                in the research note: 126-378.
            vol_window: bars used to estimate realized vol for sizing.
                60 days is industry standard; shorter (20) overreacts
                to vol shocks, longer (120) underreacts.
            target_vol: per-asset *individual* annualized vol target,
                in fractional units (0.10 = 10% ann). Used to compute
                the pre-cap inverse-vol weight.
            max_weight_per_asset: hard cap on a single asset's weight,
                in fractional units. Prevents one low-vol asset from
                hoarding all the budget. 0.30 = 30% of equity.
            rebalance_period: bars between weight applications. Weights
                are *computed* every bar but only *applied* every N bars
                (ffill in between). 21 = monthly on US-equity calendar,
                21 ≈ monthly on FX too. 1 = daily.
            periods_per_year: annualization base. 252 for equities/FX,
                365 for crypto. Used only to annualize the realized vol.
            min_valid_history: minimum number of valid closes an asset
                must have accumulated before it becomes eligible. Default
                ``lookback + vol_window``, which guarantees both the
                signal and the vol estimate are filled.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if not 0 < max_weight_per_asset <= 1:
            raise ValueError(f"max_weight_per_asset must be in (0, 1], got {max_weight_per_asset}")
        if rebalance_period < 1:
            raise ValueError(f"rebalance_period must be >= 1, got {rebalance_period}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.lookback = int(lookback)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.max_weight_per_asset = float(max_weight_per_asset)
        self.rebalance_period = int(rebalance_period)
        self.periods_per_year = int(periods_per_year)
        self.min_valid_history = (
            int(min_valid_history)
            if min_valid_history is not None
            else self.lookback + self.vol_window
        )

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if not isinstance(close, pd.DataFrame):
            raise TypeError("close must be a pandas DataFrame")
        if close.empty:
            return close.copy().astype(float)

        # ---- Signal: sign of past-N return. pct_change(L) at bar t uses
        # close[t] and close[t-L], both known by EoD t — the engine then
        # shifts the whole weight panel by 1 so we trade at t+1.
        # fill_method=None disables pandas' deprecated auto-pad of NaNs,
        # which would otherwise silently extend the signal across gaps. ----
        past_ret = close.pct_change(self.lookback, fill_method=None)
        sign_long = past_ret > 0  # NaN > 0 is False, which is what we want

        # ---- Realized vol from daily log returns; annualized. ----
        daily_ret = close.pct_change(1, fill_method=None)
        realized_std = daily_ret.rolling(self.vol_window, min_periods=self.vol_window).std(ddof=0)
        realized_vol_ann = realized_std * np.sqrt(float(self.periods_per_year))

        # ---- Eligibility: enough history AND finite vol AND finite signal. ----
        valid_count = close.notna().astype(int).cumsum()
        enough_history = valid_count >= self.min_valid_history
        finite_vol = realized_vol_ann.gt(0.0) & realized_vol_ann.notna()
        finite_sig = past_ret.notna()
        eligible = enough_history & finite_vol & finite_sig

        # ---- Pre-cap inverse-vol weight, zero where signal is not long. ----
        # Suppress div-by-zero RuntimeWarnings: we already mask via finite_vol.
        with np.errstate(divide="ignore", invalid="ignore"):
            raw = self.target_vol / realized_vol_ann
        raw = raw.where(eligible & sign_long, other=0.0).fillna(0.0)

        # ---- Per-asset cap. ----
        w_capped = raw.clip(upper=self.max_weight_per_asset)

        # ---- Long-only no-leverage normalization: only rescale rows whose
        # sum exceeds 1; leave under-budget rows alone so the residual is
        # genuine cash. ----
        row_sum = w_capped.sum(axis=1)
        scale = pd.Series(1.0, index=w_capped.index)
        over = row_sum > 1.0
        scale.loc[over] = 1.0 / row_sum.loc[over]
        w_norm = w_capped.mul(scale, axis=0)

        # ---- Rebalance gating: recompute every bar, apply every N bars.
        # Bars between rebalances ffill the most-recent applied row. ----
        if self.rebalance_period > 1:
            rebal_mask = np.arange(len(w_norm)) % self.rebalance_period == 0
            w_gated = w_norm.where(pd.Series(rebal_mask, index=w_norm.index), other=np.nan)
            w_norm = w_gated.ffill().fillna(0.0)

        return w_norm.astype(float)
