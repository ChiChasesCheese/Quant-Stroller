"""LotteryAnomaly — cross-sectional MAX-lottery long/short strategy.

Wraps :func:`quant.alpha.lottery.max_lottery_ls_weights` in a config-driven
container so the same strategy object can be exercised from the research
harness (``run_experiment``), a Streamlit / web report, or a live-side
driver — the shape ``target_weights(bundle) -> DataFrame`` is what the
harness's ``SignalFn`` seam expects.

Economic thesis and construction details live in :mod:`quant.alpha.lottery`.
This module is the deployable strategy face.

Portfolio conventions
---------------------
The default is a *dollar-neutral* long/short book — the long leg holds the
bottom-``quantile`` MAX names equally, the short leg holds the top-
``quantile`` names equally, gross exposure per side = 1.0, portfolio gross
= 2.0. The long-only variant (``long_short=False``) zeros the short leg
and holds only the low-MAX bucket at 100% gross.

Nothing here reads bars beyond ``t``; the standard causal shift is done by
the harness engine when it converts weights into next-bar fills.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.lottery import max_lottery_ls_weights


class LotteryAnomaly:
    """MAX-lottery cross-sectional long-short (or long-only) strategy.

    Args:
        lookback: MAX signal window in trading days. Bali-Cakici-Whitelaw
            use ~21 (one month); the paper's evidence is robust across
            10 / 20 / 30 / 40 windows and this class exposes that as a
            parameter for the robustness gate.
        holding: rebalance period in trading days. 21 ≈ monthly, matching
            the original paper's monthly cross-sectional sort. Weekly
            rebalance (5) increases turnover cost linearly.
        quantile: bucket size on each side; e.g. 0.2 → long the bottom
            20% MAX names, short the top 20%. Must be in (0, 0.5].
        long_short: True (default) → dollar-neutral L/S. False →
            long-only (short leg dropped), retaining only the low-MAX
            side.
    """

    name = "lottery_anomaly"

    def __init__(
        self,
        lookback: int = 20,
        holding: int = 21,
        quantile: float = 0.2,
        *,
        long_short: bool = True,
    ) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if holding < 1:
            raise ValueError(f"holding must be >= 1, got {holding}")
        if not 0.0 < quantile <= 0.5:
            raise ValueError(f"quantile must be in (0, 0.5], got {quantile}")
        self.lookback = int(lookback)
        self.holding = int(holding)
        self.quantile = float(quantile)
        self.long_short = bool(long_short)

    def target_weights(self, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Compute weights for the harness SignalFn seam."""
        return max_lottery_ls_weights(
            bundle,
            lookback=self.lookback,
            holding=self.holding,
            quantile=self.quantile,
            long_short=self.long_short,
        )

    def __call__(self, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return self.target_weights(bundle)


__all__ = ["LotteryAnomaly"]
