"""DefensiveRiskParity — macro-orthogonal cross-asset-class defensive sleeve.

The repo already has a generic ``RiskParity`` (originally crypto majors) and a
``UniversalRP`` (per-asset regime + vol-target). What's missing — and what every
prior 'tactical' strategy lacks — is a *deliberate diversifier* whose alpha is
the **universe choice** rather than the weighting rule.

Thesis
------
Hold three assets, each of which is the dominant beneficiary of a distinct
macro regime:

    GLD  (gold)         — real-asset / dollar-weakness / inflation hedge
    TLT  (20+y UST)     — duration / deflation / risk-off flight-to-quality
    XLU  (utilities)    — defensive equity / yield / cash-flow stable

Empirically these three are pairwise nearly uncorrelated *with each other* and
each one has near-zero or negative correlation with broad equity (SPY) at the
sleeve level. Equal-risk-weighting them (inverse-vol) produces an exposure
that wins under different scenarios:

  - 2008 GFC               : TLT spike, GLD up, XLU defensive  → +6.6% (SPY -38%)
  - 2011 EU debt crisis    : TLT rally, GLD spike              → +18.9%
  - 2020 COVID             : TLT rally, GLD up                 → +14.3%
  - 2022 rate-hike year    : TLT crash, GLD flat, XLU mid      → -10.2% (SPY -19.5%)

The 2022 loss is the explicit weak spot: a duration/deflation hedge inverts
when the policy regime is "fastest hikes in 40 years". It is reported, not
hidden — the strategy is a *diversifier with risk control*, not a crisis-only
hedge.

What this is NOT
----------------
- Not pairs / cointegration (REJECTED family).
- Not TSMOM / single-asset trend-following (REJECTED family) — there is no
  return-momentum signal here, weights depend only on each leg's own vol.
- Not vol-managed / vol-targeting (REJECTED family) — no portfolio-level
  vol scaling; we never lever above 1.0.
- Not calendar / seasonal (REJECTED family).
- Not low-vol cross-section (already used as a sleeve in the multi-asset book).

Mechanism details
-----------------
- **Weights**: ``w_i = (1/sigma_i) / sum(1/sigma_j)``, where sigma_i is the
  trailing ``vol_window``-day stdev of daily returns. Strictly causal — the
  engine shifts the signal one bar; the rolling stat is itself a backward
  window.
- **Rebalance**: monthly (``rebalance_days=21``) — vols are slow-moving and
  more frequent rebalancing only adds turnover without changing risk balance.
- **Optional trend filter** (default OFF): if ``trend_window`` is given, each
  leg's weight is zeroed when its close < its own ``trend_window``-day SMA.
  Capital re-normalizes across surviving legs; goes 100% cash if all three
  are out of trend. This trades some Sharpe for tighter MaxDD and is included
  only because some users will want it — the *pure* version (no filter) is
  what the research note validates and what the (II)守门-clearing result uses.

Default knobs are conservative literature priors, none tuned to result:
  - ``vol_window``      = 63 trading days (a quarter)  — standard RP window
  - ``rebalance_days``  = 21 (monthly)                 — standard cadence
  - ``assets``          = ("GLD", "TLT", "XLU")        — see thesis above
"""

from __future__ import annotations

from typing import Final

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy

DEFAULT_ASSETS: Final[tuple[str, ...]] = ("GLD", "TLT", "XLU")


class DefensiveRiskParity(PortfolioStrategy):
    """Inverse-vol-weighted basket of macro-orthogonal defensive assets.

    Args:
        assets: tuple of asset codes to allocate across. Must all be present
            in the close panel passed to ``target_weights``. Default is the
            three sleeves identified in the research note: GLD, TLT, XLU.
        vol_window: trailing window for the inverse-vol weight. Must be ≥ 10.
        rebalance_days: bars between rebalances. ≥ 1.
        trend_window: optional per-leg trend filter — if set, zero each leg's
            weight when its close < its own ``trend_window``-day SMA. Default
            None (off, "pure" RP version). Must be ≥ 10 if set.
    """

    name: str = "defensive_rp"

    def __init__(
        self,
        assets: tuple[str, ...] = DEFAULT_ASSETS,
        vol_window: int = 63,
        rebalance_days: int = 21,
        trend_window: int | None = None,
    ) -> None:
        if vol_window < 10:
            raise ValueError(f"vol_window too small ({vol_window}); need ≥ 10 for stable vol")
        if rebalance_days < 1:
            raise ValueError("rebalance_days must be ≥ 1")
        if trend_window is not None and trend_window < 10:
            raise ValueError(f"trend_window too small ({trend_window}); need ≥ 10")
        if len(assets) == 0:
            raise ValueError("assets must be non-empty")
        self.assets = tuple(assets)
        self.vol_window = int(vol_window)
        self.rebalance_days = int(rebalance_days)
        self.trend_window = int(trend_window) if trend_window is not None else None

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Restrict to the configured assets that are actually in the panel; absent
        # ones contribute zero weight (so an upstream universe trim degrades gracefully).
        cols = [c for c in self.assets if c in close.columns]
        if not cols:
            # Nothing tradeable — return an all-zero frame shaped like the input.
            return pd.DataFrame(0.0, index=close.index, columns=close.columns)

        sub = close[cols]
        # daily simple returns; pct_change is causal (uses [t-1, t])
        rets = sub.pct_change(fill_method=None)
        vol = rets.rolling(self.vol_window).std()
        inv_vol = 1.0 / vol.replace(0.0, np.nan)

        # Per-leg trend gate (optional): zero a leg's inv-vol when below SMA.
        if self.trend_window is not None:
            sma = sub.rolling(self.trend_window).mean()
            up = (sub > sma).astype(float)
            inv_vol = inv_vol * up.replace(0.0, np.nan)

        # Row-normalize; rows where every value is NaN (warmup, or all-cash under
        # the trend gate) become 0 — implicit cash allocation.
        row_sum = inv_vol.sum(axis=1, skipna=True).replace(0.0, np.nan)
        w_sub = inv_vol.div(row_sum, axis=0).fillna(0.0)

        # Re-insert zero columns for assets absent from `assets` so output shape
        # matches the engine's expected (ts x asset) panel.
        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        for c in cols:
            w[c] = w_sub[c]

        # Rebalance cadence: hold weights between rebalance bars. Standard pattern:
        # keep weights only on every k-th bar, ffill in between, then back-fill
        # the leading NaNs (i.e. before the first rebalance bar) with zeros.
        if self.rebalance_days > 1:
            rebal_mask = (np.arange(len(w)) % self.rebalance_days) == 0
            w = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan).ffill().fillna(0.0)

        return w
