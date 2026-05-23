"""Time-Series Momentum with Volatility Targeting.

Economic thesis
---------------
**Time-series momentum (TSMOM)** is the empirical fact that an asset's *own*
past return predicts its next-period return, separate from any
cross-sectional ranking effect:

  - Moskowitz, Ooi & Pedersen, "Time Series Momentum" (Journal of Financial
    Economics, 2012). Documented in 58 instruments across equity indices,
    bonds, commodities, and currencies from 1965-2009. Sharpe ≈ 1.0+ when
    combined with **volatility-scaled position sizing**.
  - Hurst, Ooi & Pedersen, "A Century of Evidence on Trend-Following
    Investing" (AQR, 2017): extends the same construction back to 1880;
    profits per-decade are remarkably stable.
  - The vol-scaling layer is independently motivated: Moreira & Muir,
    "Volatility-Managed Portfolios" (JF 2017) show that *scaling exposure
    inversely with variance* raises Sharpe on the market portfolio because
    variance is a strong negative predictor of risk-adjusted returns
    (Ang-Hodrick-Xing-Zhang 2006).

Combining them — sign(trailing return) * (sigma_target / sigma_realized) — is the
canonical AQR / Bridgewater "managed-futures" construction. The two layers
attack different sources of bleed:

  - The sign filter avoids the deep drawdowns of pure buy-and-hold during
    macro bear markets (2008, 2022) by going to cash when momentum is
    negative.
  - The vol scaling compresses risk inside each regime, so a 2020-Q1-style
    vol spike does not blow up the position even if the sign filter has
    not yet flipped.

Why this is a complement, not a duplicate, of the repo's existing strategies
---------------------------------------------------------------------------
The repo already ships nine portfolio strategies plus three single-asset
ones. The momentum-family entries are:

  - ``trend_following.py``: Donchian *channel breakout* (event-driven,
    binary; flips on new N-day highs/lows). No vol scaling. Equal-weight
    across the long set.
  - ``dual_momentum.py``, ``dual_momentum_v2.py``: cross-asset rotation
    (asset vs cash), Gary Antonacci style. Single asset chosen per bar.
  - ``cs_momentum.py``, ``topk_momentum_rp.py``, ``momentum_tilted_rp.py``:
    *cross-sectional* — long top-N ranked by past return. Needs ≥3 names
    to be meaningful.

TSMOM-VT is the missing canonical construction:

  - **Time-series**, not cross-sectional: each asset's signal depends only
    on its own history. Works perfectly on a 1-asset panel.
  - **Sign-of-return**, not channel breakout: no high-water-mark
    self-reference. Smooth boolean from a continuous quantity.
  - **Per-asset volatility scaling**: same target risk budget regardless
    of which asset is firing.

Correlation with the existing book should be < 0.4 mechanically:

  - vs trend_following: different signal mechanism (sign vs breakout) → low
    timing overlap.
  - vs dual_momentum: dual_momentum is winner-take-all between asset and
    cash; TSMOM-VT runs every asset independently at fractional weight.
  - vs cs_momentum/topk_momentum_rp: those need cross-section; on a
    1-asset panel they would degenerate.

Signal construction
-------------------
For each asset *i* at bar *t* (all rolling stats use **only** information
available at the close of *t*; the portfolio engine adds the additional
one-bar execution shift):

  1.  trailing return     r_{i,t}   = close_{i,t} / close_{i,t - L} - 1
  2.  binary sign signal  s_{i,t}   = 1 if r_{i,t} > 0, else 0   (long-only)
  3.  realized vol (ann)  sigma_{i,t}   = std(log_ret_i, W) * sqrt(periods_per_year)
  4.  raw weight          w*_{i,t}  = s_{i,t} * (sigma_target / sigma_{i,t})
  5.  per-asset cap       w_{i,t}   = min(w*_{i,t},  cap_asset)
  6.  total cap           rescale so   Σ_i w_{i,t} ≤ max_total_weight

Default parameters (literature, not tuned)
------------------------------------------
- ``mom_lookback = 252``    — 12 months, Moskowitz-Ooi-Pedersen original.
- ``vol_window = 60``       — 3 months, AQR managed-futures convention.
- ``target_vol = 0.10``     — 10% annualized per-asset risk budget.
- ``max_total_weight = 1.0``— long-only, no leverage (matches engine).

The grid search in ``research/tsmom_vt_backtest.py`` exists purely to verify
stability around the literature centre. Departures from the defaults
require an out-of-sample justification.

What's intentionally *not* here
-------------------------------
- **Shorting.** The Strategy/PortfolioStrategy ABCs and the engine are
  long-only. Going short on negative-sign assets (as in the original 2012
  paper) would double the alpha but cannot be expressed in the current
  framework. Recorded as a future-work item in the research note.
- **Smooth (z-score) sizing.** Some implementations replace the hard sign
  with tanh(r / sigma) so position size scales with conviction. We keep the
  binary sign because (a) it is the canonical formulation and (b) it is
  not a free knob — smoothing would invite in-sample tuning.
- **Multi-horizon ensemble.** The 2012 paper averages 1-, 3-, 12-month
  signals. We expose only the 12-month signal by default and demonstrate
  stability across lookbacks in the validation harness. Ensembling could
  be added as a thin wrapper.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMOMVolTargeted(PortfolioStrategy):
    """Time-series momentum (sign-of-trailing-return) with inverse-vol sizing."""

    name = "tsmom_vt"

    def __init__(
        self,
        mom_lookback: int = 252,
        vol_window: int = 60,
        target_vol: float = 0.10,
        max_asset_weight: float | None = None,
        max_total_weight: float = 1.0,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            mom_lookback: bars used to compute the trailing return. Defaults to
                252 (≈ 1 year of trading days) per Moskowitz-Ooi-Pedersen 2012.
            vol_window: rolling window for realized-volatility annualized via
                ``sqrt(periods_per_year)``. AQR convention is 60 (~3 months).
            target_vol: per-asset annualized vol target. The raw weight
                ``sigma_target / sigma_realized`` produces an asset position whose
                ex-ante vol equals this value (before the per-bar caps below).
            max_asset_weight: hard cap on any single asset's weight before
                the total-weight rescale. ``None`` defaults to
                ``max_total_weight`` (i.e. no per-asset cap; the total cap
                does all the work). Useful when running on a single-asset
                panel where you want the cap to bind at 1.0.
            max_total_weight: ceiling on Σ_i w_i across all assets. After
                computing raw weights, if the row sum exceeds this, the
                whole row is rescaled down to exactly this value. Long-only
                and unlevered when set to ``1.0``.
            periods_per_year: annualization base. 252 for daily equity bars,
                365 for daily crypto / 24-7 markets, 52 for weekly bars.
        """
        if mom_lookback < 2:
            raise ValueError(f"mom_lookback must be >= 2, got {mom_lookback}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if max_total_weight <= 0:
            raise ValueError(f"max_total_weight must be > 0, got {max_total_weight}")
        if max_asset_weight is not None and max_asset_weight <= 0:
            raise ValueError(f"max_asset_weight must be > 0, got {max_asset_weight}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.mom_lookback = int(mom_lookback)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.max_asset_weight = float(max_asset_weight) if max_asset_weight is not None else None
        self.max_total_weight = float(max_total_weight)
        self.periods_per_year = int(periods_per_year)
        self.name = f"tsmom_vt_L{mom_lookback}_W{vol_window}_v{target_vol:g}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # close may have leading NaNs for assets not yet listed; pandas
        # rolling tolerates this so long as min_periods is honored.
        # We deliberately do NOT shift inside the strategy: the close[t]
        # signal is the strategy's decision at end-of-bar t, and the
        # portfolio engine then applies a one-bar execution shift. See
        # CLAUDE.md and portfolio_engine.py for the causality contract.
        log_close = np.log(close)
        log_ret = log_close.diff()

        # ---- momentum signal: sign of trailing total return ----
        # close[t]/close[t-L] - 1 > 0  ⇔  log_close[t] - log_close[t-L] > 0
        trailing = log_close - log_close.shift(self.mom_lookback)
        signal = (trailing > 0).astype(float)
        # Leading bars before any lookback is available get a zero signal,
        # not "False because NaN > 0 is False". Be explicit: where trailing
        # is NaN, signal must be 0 (no position).
        signal = signal.where(trailing.notna(), 0.0)

        # ---- realized vol, annualized ----
        # ddof=0 to match the engine's vol_target helper in regime.py; with
        # min_periods=vol_window we guarantee leading NaN until the window
        # is fully populated.
        vol = log_ret.rolling(self.vol_window, min_periods=self.vol_window).std(ddof=0) * np.sqrt(
            self.periods_per_year
        )

        # ---- inverse-vol scaling ----
        # sigma_target / sigma_realized.  Where vol is 0 (constant price across the
        # window: dead market or stub data) we set scaling to 0 — there is
        # no "right" size; safest is no position. Where vol is NaN (warmup),
        # also 0.
        with np.errstate(divide="ignore", invalid="ignore"):
            scaling = self.target_vol / vol
        scaling = scaling.replace([np.inf, -np.inf], np.nan)
        scaling = scaling.where(vol > 0).fillna(0.0)

        # ---- combine to raw asset weights ----
        raw = signal * scaling

        # ---- per-asset cap (clip from above) ----
        if self.max_asset_weight is not None:
            asset_cap = self.max_asset_weight
        else:
            # When no explicit per-asset cap is set, allow any single asset
            # to take the full max_total_weight on its own. The total cap
            # below then does the renormalization.
            asset_cap = self.max_total_weight
        raw = raw.clip(lower=0.0, upper=asset_cap)

        # ---- total cap (rescale rows whose sum exceeds the budget) ----
        row_sum = raw.sum(axis=1)
        # Where the row already fits, scale = 1.  Where it exceeds,
        # scale = max_total / row_sum  (always < 1).  Where row_sum is 0,
        # the multiplication doesn't matter and we set scale = 1 for
        # numerical hygiene.
        scale = pd.Series(1.0, index=raw.index)
        over = row_sum > self.max_total_weight
        with np.errstate(divide="ignore", invalid="ignore"):
            scale = scale.where(~over, self.max_total_weight / row_sum)
        scale = scale.replace([np.inf, -np.inf], 1.0).fillna(1.0)

        weights = raw.mul(scale, axis=0).fillna(0.0)
        return weights
