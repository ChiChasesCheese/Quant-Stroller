"""Time-series momentum (AQR) — vol-targeted, multi-asset, long-only.

Economic thesis
---------------
Moskowitz-Ooi-Pedersen, "Time Series Momentum" (JFE 2012, vol. 104, pp. 228-
250) is the canonical paper. Across 58 instruments in four asset classes
(equity indices, fixed-income futures, FX, commodities), the sign of the past
12-month return is a robust positive predictor of the next 1-month return.
The effect:

  - Survives 60+ years of pre-publication data and another 12 years of
    post-publication data (Hurst-Ooi-Pedersen, 2017 AQR working paper
    "A Century of Evidence on Trend-Following Investing").
  - Is *per-asset* (vs cross-sectional momentum which ranks across the
    universe), so it cleanly separates timing from selection.
  - Is associated with both a behavioral story (initial under-reaction,
    later over-reaction; Hong-Stein 1999) and a hedging-pressure story
    (commodity producers buying insurance create return predictability).

The strategy implemented here is the long-only vol-targeted variant
that dominates the managed-futures industry's assets under management.
A long-short version is conceptually a one-line change (drop the
``signal > 0`` mask, use signed weights) but requires shorting capacity
which the ``PortfolioStrategy`` ABC's long-only contract does not support.

Difference from ``trend_following.py`` (Donchian) in this repo
-------------------------------------------------------------
Both strategies sit under the "time-series momentum" theoretical umbrella
but use mechanically different signals and produce different equity curves:

  - **Donchian (existing)**: enter long when ``close > rolling_max(N)``,
    exit when ``close < rolling_min(M)``. Event-based, binary signal,
    no volatility scaling. Whipsaws in range markets every time the
    range bound is touched.
  - **TSMOM (this)**: signal is ``sign(close[t] / close[t - lookback] - 1)``.
    Smooth (recomputed every bar, not event-triggered), with explicit
    volatility scaling so each asset contributes ~equal risk to the
    portfolio. Substantially lower turnover, less prone to chop-induced
    whipsaws, and the AQR-canonical implementation. Less prone to
    catching the *exact* turning point, more prone to catching the
    bulk of a sustained move.

Empirically, on the same panel and window, TSMOM tends to have lower
Sharpe in trending regimes (Donchian rides the move from earlier) but
higher Sharpe in mixed / mean-reverting regimes (no whipsaw entries).
The two should be modestly correlated (~0.3-0.5) — useful as a
complement, not a substitute.

Position sizing — why volatility targeting matters here
-------------------------------------------------------
If we equally weight {EUR/USD, USD/JPY, WTI} when all three flash a
long signal, WTI (annualized vol ~35%) would dwarf EUR/USD (vol ~7%)
in the portfolio risk budget. The single-asset USD/EUR signal would
be effectively decorative.

Vol scaling fixes this:

    raw_w_i = (target_vol_annualized / realized_vol_i) * 1[signal_i > 0]

Each currently-long asset gets a *target* contribution of ``target_vol``
to portfolio variance. After this scaling, EUR/USD and WTI contribute
the same volatility, regardless of their native sizes. The strategy
becomes a true diversified-momentum portfolio.

When more than enough signals fire to fill the book (sum of raw_w > 1),
we normalize down. When fewer fire, the unused capital is cash. This
honors the ``PortfolioStrategy`` long-only-no-leverage contract.

Implementation choices
----------------------
- **Signal**: ``np.sign(close.pct_change(lookback))``. Returns +1 / 0 / -1.
  We only act on the +1 case (long-only) but the 0 case (exact zero, rare)
  is correctly zeroed out.

- **Vol estimate**: rolling std of daily simple returns over ``vol_window``
  days, annualized by ``sqrt(periods_per_year)``. Simple stdev is more
  stable than EWMA on daily data; the difference at 60-day window is
  negligible for sizing.

- **Causality**: both ``pct_change(lookback)`` and ``rolling(vol_window).std()``
  are strictly backward-looking. Plus the ``shift(1)`` baked into
  ``PortfolioEngine`` means every weight at execution time t uses only
  data through close of t-1.

- **Rebalance cadence**: weights are computed daily but acted on every
  ``rebalance_days`` bars. Defaults to weekly (5 trading days) — TSMOM
  signal is slow-moving (12-month lookback), so daily rebalance is a fee
  drag with no information gain.

- **Eligibility**: an asset must have ``≥ lookback + vol_window`` valid
  closes ending at t before its signal counts. Suppresses the first-year
  warm-up artifacts on newly-listed instruments.

- **What is intentionally *not* here**:
    * **Long-short**: requires negative weights, which ``PortfolioStrategy``
      does not support. Code is structured so flipping to long-short is a
      6-line patch (drop the ``> 0`` mask, normalize by ``abs().sum()``).
    * **Cross-asset covariance**: full risk-parity-style covariance
      weighting (Maillard-Roncalli-Teiletche 2010) would be a richer model.
      For 5-10 mostly-uncorrelated assets the inverse-vol diagonal
      approximation captures the bulk of the risk-equalizing benefit
      with much less estimation noise.
    * **Asset-specific lookbacks**: AQR's published variant uses a blend
      of 1M, 3M, and 12M signals. We use a single ``lookback`` for
      transparency; multi-horizon blending is a parameter sweep away.
    * **Skip-month**: Asness-style 12-2 (skip the most recent month to
      reduce short-term reversal contamination). Optional via ``skip``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMomentum(PortfolioStrategy):
    """Vol-targeted long-only time-series momentum portfolio strategy."""

    name = "tsmomentum"

    def __init__(
        self,
        lookback: int = 252,
        vol_window: int = 60,
        target_vol: float = 0.10,
        rebalance_days: int = 5,
        skip: int = 0,
        periods_per_year: int = 252,
        max_weight: float = 0.5,
    ) -> None:
        """
        Args:
            lookback: bars used for the momentum return. 252 ≈ 12 trading
                months, the Moskowitz-Ooi-Pedersen baseline. Shorter (63,
                126) makes the strategy faster-reacting at the cost of more
                whipsaws.
            vol_window: bars used for the rolling realized-volatility
                estimate. 60 is the AQR standard; 30 reacts faster, 90 is
                more stable.
            target_vol: per-asset annualized volatility budget. 0.10 = 10%
                annualized. With ``periods_per_year=252`` and ``target_vol=0.10``
                an asset with realized vol of 20% annualized gets a raw
                weight of 0.5 (before normalization). Setting this too
                high produces aggregate weights > 1 most of the time
                (then normalized down anyway). 0.05-0.15 is reasonable.
            rebalance_days: rebalance every N bars. 1 = daily (high
                turnover, ~30% / yr in fees alone at 2 bps x 5 assets);
                5 = weekly (default; matches the slow nature of the
                signal); 21 = monthly.
            skip: bars to skip between today and the end of the lookback
                window. Asness-style 12-2 = ``lookback=252, skip=21``
                drops the most recent month, reducing short-term-reversal
                contamination. Default 0 (no skip).
            periods_per_year: annualization base for vol. 252 for FX /
                equities, 365 for crypto-only panels.
            max_weight: cap on any single asset's weight after vol scaling
                but before normalization. 0.5 means no asset can be more
                than half the book even if its vol scaling implies higher.
                This is a sanity guardrail against a vol estimate that
                collapses to near-zero on a recently flat asset.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if vol_window < 5:
            raise ValueError(f"vol_window must be >= 5, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if skip < 0:
            raise ValueError(f"skip must be >= 0, got {skip}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if not (0 < max_weight <= 1):
            raise ValueError(f"max_weight must be in (0, 1], got {max_weight}")

        self.lookback = int(lookback)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.rebalance_days = int(rebalance_days)
        self.skip = int(skip)
        self.periods_per_year = int(periods_per_year)
        self.max_weight = float(max_weight)
        self.name = f"tsmom_lb{lookback}_vw{vol_window}_tv{target_vol:g}_rb{rebalance_days}" + (
            f"_sk{skip}" if skip > 0 else ""
        )

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # ---- Momentum signal: sign of past ``lookback``-bar return,
        # optionally skipping the most recent ``skip`` bars (Asness 12-2).
        # When ``skip > 0`` we compute ``close[t-skip] / close[t-skip-lookback] - 1``
        # by shifting both close references — fully backward-looking.
        if self.skip > 0:
            shifted = close.shift(self.skip)
            ret = shifted.pct_change(self.lookback)
        else:
            ret = close.pct_change(self.lookback)

        # np.sign preserves NaN. Cast to float (signal in {-1.0, 0.0, +1.0, NaN}).
        sign = pd.DataFrame(
            np.sign(ret.to_numpy()), index=ret.index, columns=ret.columns, dtype=float
        )

        # ---- Realized vol: rolling stdev of daily simple returns, annualized.
        daily_ret = close.pct_change()
        vol = daily_ret.rolling(self.vol_window).std() * np.sqrt(self.periods_per_year)

        # ---- Inverse-vol raw weight, gated on positive momentum.
        # Avoid divide-by-zero on a perfectly flat asset (vol = 0).
        safe_vol = vol.replace(0, np.nan)
        raw_w = (self.target_vol / safe_vol) * (sign > 0).astype(float)

        # ---- Per-asset weight cap. Prevents the inverse-vol blow-up when
        # a freshly-listed asset has only a handful of returns and vol is
        # tiny by accident.
        raw_w = raw_w.clip(upper=self.max_weight)

        # ---- Eligibility: enough history for both the signal AND the vol.
        # The signal needs ``lookback + skip + 1`` valid closes (so the
        # pct_change is computable); the vol estimate needs ``vol_window + 1``
        # valid closes. Take the max — these two warm-ups overlap, so
        # adding them double-counts.
        min_history = max(self.lookback + self.skip, self.vol_window) + 1
        cum_valid = close.notna().astype(int).cumsum()
        eligible = cum_valid >= min_history
        raw_w = raw_w.where(eligible, other=0.0)
        # Final NaN scrub (signal or vol may still be NaN at warm-up edges).
        raw_w = raw_w.fillna(0.0)

        # ---- Normalize to ≤ 1 (long-only no-leverage). When the sum
        # exceeds 1, scale proportionally; when it's under 1, the
        # difference is held in cash. Keeps the per-asset relative
        # risk balance intact.
        row_sum = raw_w.sum(axis=1)
        scale = pd.Series(1.0, index=raw_w.index)
        scale = scale.where(row_sum <= 1.0, other=1.0 / row_sum.replace(0, np.nan))
        scale = scale.fillna(1.0)
        w = raw_w.mul(scale, axis=0)

        # ---- Rebalance cadence. Recompute daily, act every
        # ``rebalance_days``. The weights on non-rebalance bars carry over
        # from the last rebalance (typical practice — daily trading of a
        # 252-day signal is pure fee burn).
        if self.rebalance_days > 1:
            rebalance_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
