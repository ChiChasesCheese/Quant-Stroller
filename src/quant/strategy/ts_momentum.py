"""Time-Series Momentum (TSMOM) with inverse-volatility position sizing.

Economic thesis
---------------
Moskowitz, Ooi & Pedersen (2012), "Time Series Momentum" (J. Financial
Economics 104, 228-250), establish that for *every* major asset class
studied — equity index futures, currencies, sovereign bonds, commodities
— the sign of the trailing 12-month excess return is a robust positive
predictor of the next-month excess return. This is the per-asset analogue
of cross-sectional momentum (Jegadeesh-Titman 1993): instead of asking
"which asset has done best vs others", you ask "has *this* asset done
better than zero recently". The effect is documented out-of-sample on
~150 years of futures-style data (Hurst-Ooi-Pedersen 2017 extension),
which is essentially the longest credible OOS window in finance.

What's structurally different from the existing strategies in this repo:

  - ``cs_momentum``     ranks assets cross-sectionally and goes top-K.
    Always fully invested in the K winners; only the *identity* of
    winners varies.
  - ``dual_momentum``   rotates monthly into a single winner or a single
    safe asset (binary, full-port allocation).
  - ``trend_following`` Donchian-channel breakout; an event-driven
    timing rule, not a sign-of-return rule.
  - ``risk_parity``     inverse-vol but no timing — always invested.
  - ``momentum_tilted_rp`` tilts RP weights by CS momentum z-score.
  - **TSMOM**           per-asset binary timing (in/out independently)
    PLUS inverse-vol sizing on the assets that are "in". Allocations
    can shrink to zero across the whole panel during global bear
    regimes (cash buffer), which none of the above do.

The combination — independent per-asset gates + inverse-vol sizing —
is what makes TSMOM the dominant academic benchmark for "managed
futures" / CTA strategies (AQR, Man-AHL, Aspect Capital all run
variants). On a equity-only universe it is essentially a "trend
following on stocks" diversifier: high cash allocation during regime
breakdowns (Q1 2020 COVID, Q1-Q3 2022 inflation shock), and full
risk-on during clean uptrends (most of 2017, late 2020, 2023-2024).

Signal construction
-------------------
For each asset *i* and bar *t*:

  raw_mom_i,t  = close_{t-skip} / close_{t-lookback} - 1     # skip-month gap
  in_trend_i,t = (raw_mom_i,t > 0)                            # binary gate
  realized_vol_i,t  =  ann_factor · std(daily_returns over vol_window)
  inv_vol_i,t  = target_vol / realized_vol_i,t                # per-asset scalar
  raw_weight_i,t = in_trend_i,t · clip(inv_vol_i,t, 0, max_weight_per_asset)

Then normalize across the panel so the sum stays ≤ 1.0 (long-only,
no leverage; see ``PortfolioStrategy`` contract). If the sum of raw
weights is < 1.0, the remainder is cash — which is the structural
edge of TSMOM in down-trending regimes.

Causality
---------
Every rolling stat is ``.shift(1)``-ed inside ``target_weights``, so a
signal computed from data through close-of-day t is acted on no earlier
than the close of day t+1 (which is when the portfolio engine actually
fills the rebalance order). This matches the discipline already in use
in ``trend_following.py``, ``risk_parity.py`` and ``cs_momentum.py``.

The skip-month gap (``skip``) is the standard 1-month "12-1" formulation
from Jegadeesh-Titman: omitting the most recent month removes the
1-month short-term reversal contamination that would otherwise bleed
into the trailing-return signal. Disabling it (``skip=0``) yields the
purer Moskowitz-Ooi-Pedersen formulation; both are documented in the
literature, and on our daily panels the difference is small.

Long-only constraint
--------------------
``PortfolioStrategy`` is long-only by contract (weights ∈ [0, 1] per
row, row-sum ≤ 1). The original Moskowitz et al. paper allows shorts
(asymmetric long/short on the sign of trailing return). Going short
roughly doubles gross exposure but only partially boosts CAGR; on a
long-only equity universe the cash-buffer behaviour during bear regimes
is the dominant source of downside protection and is *captured* by this
implementation. A future short-enabled variant would need a different
backtest engine (the repo's PortfolioEngine doesn't support negative
weights).

Portfolio vol targeting
-----------------------
The AQR / Moskowitz-Ooi-Pedersen canonical formulation has TWO levels
of vol scaling: (i) per-asset inverse-vol weights (the ``target_vol``
arg here), and (ii) a portfolio-level realized-vol overlay that scales
the *entire* weight vector to keep the realized strategy vol at a
target. Without (ii), per-asset inverse-vol still leaves the portfolio
exposed to correlation spikes (e.g. 2022 when every equity sold off
in unison and per-asset realized vol *hadn't yet updated*). The
``portfolio_vol_target`` argument turns on (ii). It is documented as
essential by AQR ("Risk Parity, Maximum Diversification, and Minimum
Variance: An Analytic Perspective", Roncalli 2014; "Time Series
Momentum", Moskowitz-Ooi-Pedersen 2012 Eq. 5). With it disabled the
strategy is the "lite" version useful as an ablation reference.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.regime import apply_vol_target


class TSMomentum(PortfolioStrategy):
    """Per-asset time-series-momentum gate times inverse-vol weighting.

    Args:
        lookback_days: trailing return window in bars. 252 = 12 months for
            US equity daily data (also fine for FX). The 12-month horizon
            is the Moskowitz-Ooi-Pedersen canonical value with the
            strongest published evidence.
        skip_days: most-recent bars to *exclude* from the trailing return
            (Jegadeesh-Titman skip-month). 21 = ~1 trading month. Set 0
            to use the pure trailing return.
        vol_window: bars for the per-asset realized volatility estimate.
            60 ≈ 3 months — slow enough not to whipsaw on weekly noise,
            fast enough to react to regime shifts within a quarter.
        target_vol: per-asset annualized volatility target. The raw weight
            for an asset that passes the trend gate is
            ``target_vol / realized_vol``. 0.15 (15% ann) is the typical
            AQR "managed futures" sizing for single-asset legs.
        max_weight_per_asset: per-asset cap so a low-vol regime (e.g. SPY
            in 2017's calm tape) doesn't allocate 80% to one name.
        rebalance_days: bars between rebalances. 21 ≈ monthly. Daily
            rebalancing on a daily-changing inverse-vol signal costs
            ~200 bps/year in friction; monthly preserves the signal at
            a fraction of the turnover.
        assets: optional subset of panel columns to consider. None = use
            every column.
        periods_per_year: annualization base for the per-asset vol
            estimate. 252 for equity, 365 for crypto. FX uses 252 in
            practice (5-day quoting week).
        portfolio_vol_target: annualized realized-portfolio-vol target
            for the outer overlay (Moskowitz-Ooi-Pedersen Eq. 5). When
            not None, the full weight vector is rescaled by
            ``target / realized_portfolio_vol`` (clipped to ≤ 1 since
            this strategy is long-only / unlevered). Defaults to 0.15
            (15% annualized), which is the standard "AQR managed
            futures" target. Set to None to disable and recover the
            per-asset-only "lite" version.
        portfolio_vol_window: bars used to estimate realized portfolio
            vol for the outer overlay. 30 ≈ 1.5 trading months — long
            enough to be stable, short enough to react before drawdowns
            extend more than a few % of equity. Ignored when
            ``portfolio_vol_target`` is None.
    """

    name = "ts_momentum"

    def __init__(
        self,
        lookback_days: int = 252,
        skip_days: int = 21,
        vol_window: int = 60,
        target_vol: float = 0.15,
        max_weight_per_asset: float = 0.5,
        rebalance_days: int = 21,
        assets: list[str] | None = None,
        periods_per_year: int = 252,
        portfolio_vol_target: float | None = 0.15,
        portfolio_vol_window: int = 30,
    ) -> None:
        if lookback_days < 20:
            raise ValueError(f"lookback_days too small ({lookback_days}); need ≥20")
        if skip_days < 0 or skip_days >= lookback_days:
            raise ValueError(
                f"skip_days ({skip_days}) must be in [0, lookback_days={lookback_days})"
            )
        if vol_window < 10:
            raise ValueError(f"vol_window too small ({vol_window}); need ≥10")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if not 0.0 < max_weight_per_asset <= 1.0:
            raise ValueError(f"max_weight_per_asset must be in (0, 1], got {max_weight_per_asset}")
        if rebalance_days < 1:
            raise ValueError("rebalance_days must be ≥ 1")
        if periods_per_year < 1:
            raise ValueError("periods_per_year must be ≥ 1")
        if portfolio_vol_target is not None and portfolio_vol_target <= 0:
            raise ValueError(
                f"portfolio_vol_target must be > 0 or None, got {portfolio_vol_target}"
            )
        if portfolio_vol_window < 10:
            raise ValueError(f"portfolio_vol_window too small ({portfolio_vol_window})")

        self.lookback_days = int(lookback_days)
        self.skip_days = int(skip_days)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.max_weight_per_asset = float(max_weight_per_asset)
        self.rebalance_days = int(rebalance_days)
        self.assets = assets
        self.periods_per_year = int(periods_per_year)
        self.portfolio_vol_target = (
            float(portfolio_vol_target) if portfolio_vol_target is not None else None
        )
        self.portfolio_vol_window = int(portfolio_vol_window)
        pvt_tag = f"_pvt{portfolio_vol_target:g}" if portfolio_vol_target is not None else "_pvtoff"
        self.name = (
            f"tsmom_{lookback_days}_{skip_days}_v{vol_window}"
            f"_tv{target_vol:g}_r{rebalance_days}{pvt_tag}"
        )

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = self.assets if self.assets else list(close.columns)
        cols = [c for c in cols if c in close.columns]
        close_sub = close[cols]

        # -------- Trend gate: sign of (t-skip, t-lookback) return ---------
        # Using close.shift(skip)/close.shift(lookback) - 1 keeps the
        # skip-month gap explicit and avoids the subtle off-by-one of
        # close.pct_change(lookback - skip).shift(skip).
        mom_num = close_sub.shift(self.skip_days)
        mom_den = close_sub.shift(self.lookback_days)
        raw_mom = mom_num / mom_den - 1.0
        # Shift by 1: signal computed on close-of-t is acted on at t+1.
        # Cast through float to avoid the pandas object-dtype downcast warning
        # when shifting a Boolean frame that introduces NaNs.
        gate = (raw_mom > 0.0).astype(float).shift(1).fillna(0.0) > 0.5

        # -------- Per-asset realized volatility (annualized) --------------
        rets = close_sub.pct_change(fill_method=None)
        # std(ddof=0) for the same reason existing strategies use ddof=0:
        # population stdev is the unbiased ML estimator under the rolling
        # assumption and matches what AQR's own implementations report.
        vol = rets.rolling(self.vol_window).std(ddof=0).shift(1) * np.sqrt(self.periods_per_year)

        # -------- Inverse-vol weights (raw, pre-normalization) ------------
        # Guard against zero / NaN vol: a column with constant price (rare
        # holiday gap, dead asset) gets a zero weight, not infinity.
        inv_vol_weight = (self.target_vol / vol.replace(0, np.nan)).clip(
            upper=self.max_weight_per_asset
        )
        # Apply the trend gate.
        raw_w = inv_vol_weight.where(gate, 0.0).fillna(0.0)

        # -------- Long-only normalization to row-sum ≤ 1.0 ---------------
        # When the unconstrained sum exceeds 1.0 (lots of low-vol assets
        # all in trend, e.g. 2017 equity tape), scale down proportionally.
        # When it is < 1.0, leave the remainder as cash — this is the
        # structural source of TSMOM's downside protection.
        row_sum = raw_w.sum(axis=1)
        scale = (1.0 / row_sum.where(row_sum > 1.0, 1.0)).clip(upper=1.0).fillna(1.0)
        w = raw_w.multiply(scale, axis=0)

        # -------- Reindex to full column set for engine compatibility -----
        if list(w.columns) != list(close.columns):
            w = w.reindex(columns=close.columns, fill_value=0.0)

        # -------- Rebalance cadence: hold weights between rebalances ------
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # -------- Portfolio-level realized-vol overlay --------------------
        # Outer scaling: shrink (or, when allowed, expand) the whole weight
        # vector so realized strategy vol tracks ``portfolio_vol_target``.
        # ``apply_vol_target`` does this via the daily portfolio-return
        # series computed from (weights.shift(1) * returns). Capped at
        # max_leverage=1.0 — we are long-only / unlevered.
        if self.portfolio_vol_target is not None:
            w = apply_vol_target(
                w,
                close,
                target_vol=self.portfolio_vol_target,
                vol_window=self.portfolio_vol_window,
                max_leverage=1.0,
            )

        return w
