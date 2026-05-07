"""DualMomentumRotation — Antonacci 2014 全仓轮动.

The simplest strategy that has stood up to 30+ years of OOS validation:

    Each month:
      1. Compute each asset's 12-month return.
      2. Compare the top-ranked asset's 12M return to the safe asset's
         12M return.
      3. If top asset > safe asset:   go 100% into the top asset.
      4. Else:                        go 100% into the safe asset.

That's it. Two components:

  - **Relative momentum**: rank by 12M return, pick the winner.
  - **Absolute momentum** (dual momentum's namesake): the winner must
    beat the risk-off asset, otherwise capital goes risk-off.

Why this resists overfitting:
  - Only 3 numbers: lookback (12M), rebalance (monthly), top_k (1).
    All are 30-year literature standards, none are tuned.
  - Decisions are on RANK, not on magnitudes — noise-robust.
  - Absolute gate prevents being long during full-universe bear regimes
    (Dec 1999-2002, Oct 2007-2009, 2022) by shunting to bonds.
  - Concentration (top-1) means winner's full upside is captured —
    unlike inverse-vol which dilutes the winner's contribution.

Known OOS validation:
  - Antonacci's own paper: 1974-2013, 17.4% CAGR vs S&P 10.5%, MaxDD
    -17.8% vs -51.0%.
  - Third-party replications (Faber, ETF-Replay, AllocateSmartly) have
    all confirmed the 2014-2024 OOS extension held up — CAGR slightly
    lower (~10-12%) but MaxDD still ~half of SPY.

Implementation details:
  - We use **252 trading days** as 12 months (US equity calendar). The
    strategy also works on crypto if you use 365 calendar days; set
    ``lookback_days=365`` in that case.
  - The rank/selection happens at each rebalance date; between
    rebalances, weights don't change (drift ignored for simplicity —
    vectorbt's cash_sharing handles the re-balancing execution).
  - ``safe_asset`` must be one of the columns in the close panel.
  - No vol targeting or per-asset regime filter here — simplicity is the
    point. The absolute-momentum gate is the only risk control.

Tunable knobs (all fixed to literature values by default):
  - lookback_days   (252 for equity / 365 for crypto)
  - rebalance_days  (21 trading days or 30 calendar days = 1 month)
  - top_k           (1 — full concentration)
  - safe_asset      ("IEF" / "SHY" / "BIL" / "TLT")

Extension: top_k > 1 distributes equal weight across the k winners.
Preserves the dual-momentum logic but reduces concentration risk if
your universe has ties near the top.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class DualMomentumRotation(PortfolioStrategy):
    """Monthly all-in rotation into top-K momentum assets, or safe asset.

    Args:
        safe_asset: column name of the risk-off asset (e.g. "IEF").
            Must be in the close panel.
        lookback_days: trailing return window. 252 for equity, 365 for
            crypto-inclusive panels (7-day market).
        rebalance_days: bars between rebalances. Default 21 = 1 equity
            month. Use 30 for 7-day crypto calendars.
        top_k: how many winners to hold (equal-weighted inside). 1 =
            pure Antonacci; higher = smoother, lower turnover.
        assets: optional subset of columns to *consider* as winners.
            The safe asset is always available as the fallback even if
            it is not in this list.
    """

    name = "dual_momentum"

    def __init__(
        self,
        safe_asset: str = "IEF",
        lookback_days: int = 252,
        rebalance_days: int = 21,
        top_k: int = 1,
        assets: list[str] | None = None,
    ) -> None:
        if lookback_days < 20:
            raise ValueError(f"lookback_days too small: {lookback_days}")
        if rebalance_days < 1:
            raise ValueError("rebalance_days must be ≥ 1")
        if top_k < 1:
            raise ValueError("top_k must be ≥ 1")
        self.safe_asset = safe_asset
        self.lookback_days = int(lookback_days)
        self.rebalance_days = int(rebalance_days)
        self.top_k = int(top_k)
        self.assets = assets

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if self.safe_asset not in close.columns:
            raise ValueError(
                f"safe_asset {self.safe_asset!r} not in panel columns "
                f"{list(close.columns)}"
            )

        risk_assets = self.assets if self.assets else [
            c for c in close.columns if c != self.safe_asset
        ]
        risk_assets = [c for c in risk_assets if c in close.columns]

        # -------- 12M trailing return, shifted for causality --------
        # ``pct_change`` over N bars is equivalent to (P_t / P_{t-N}) - 1.
        # Shift by 1 so today's close isn't part of "today's" momentum.
        mom = close.pct_change(self.lookback_days).shift(1)

        # -------- Per-row selection --------
        # For each date:
        #   1. Find top-K risk assets by momentum (highest returns).
        #   2. Check absolute gate: do *any* of them beat the safe
        #      asset's momentum? If yes, allocate to the K winners
        #      (equal-weight). Keep only those that individually beat
        #      the safe asset — the others are replaced by the safe
        #      asset for that slot.
        #   3. If ALL top-K fail the gate, 100% safe asset.
        # This matches Antonacci's "dual" logic:
        #   - Relative:  rank among risk assets.
        #   - Absolute:  each winner compared to safe asset individually.

        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)

        safe_mom = mom[self.safe_asset]
        risk_mom = mom[risk_assets]

        for t in close.index:
            row = risk_mom.loc[t]
            valid = row.dropna()
            if len(valid) == 0:
                # Not enough history yet — stay in cash (all zeros).
                # Alternative: safe asset. Going to safe is more faithful
                # to the "always invested" spirit of dual momentum.
                w.at[t, self.safe_asset] = 1.0
                continue

            safe_m = safe_mom.loc[t]
            k = min(self.top_k, len(valid))
            # method='first' for deterministic tie-breaking
            top_labels = valid.nlargest(k, keep="first").index.tolist()

            per_slot = 1.0 / self.top_k
            safe_slots = 0
            for label in top_labels:
                if pd.notna(safe_m) and valid[label] > safe_m:
                    w.at[t, label] = per_slot
                else:
                    # This winner failed the absolute gate — redirect to safe.
                    safe_slots += 1
            # Fill the short-slots (either because of failed gate OR because
            # the universe has < top_k valid assets) with safe.
            empty_slots = (self.top_k - len(top_labels)) + safe_slots
            if empty_slots > 0:
                w.at[t, self.safe_asset] = (
                    w.at[t, self.safe_asset] + empty_slots * per_slot
                )

        # -------- Rebalance cadence: hold weights between rebalances --------
        # Convert the per-bar decisions to a step function that only
        # changes on rebalance dates.
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
