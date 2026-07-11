"""VIX term-structure roll-yield factor (short-vol carry).

Economic thesis
---------------
VIX futures term structure spends ~80% of trading days in *contango* (VIX3M >
VIX) because index option buyers pay a persistent variance risk premium.
A constant-maturity long-VIX-futures index (e.g. VXX) then rolls *down* the
term structure daily and bleeds premium; the mirror-image short position
(e.g. SVXY / synthetic short-VIX-future) *harvests* that premium.

Simon & Campasano ("Long Volatility Strategies with VIX Futures", 2014) show
that gating a short-vol carry position on the sign of the roll yield ---

        RY(t) = log(VIX(t) / VIX3M(t))          (negative under contango)

--- earns most of the premium while avoiding the backwardated (VIX > VIX3M)
regimes where the position is in fact *long* premium (i.e. usually bleeding).
Related lineage: Campasano-Linn (2014) VIX roll yield; Whaley (2013)
"Trading Volatility"; Standard & Poor's VIX Short-Term Futures Index
Methodology (VXX/SVXY construction).

Factors below are the strictly-causal primitives for the strategy layer.
No forward-looking data: the ratio at t uses closes at t only, and the
strategy shifts before entry.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def _slope(vix: pd.Series, vix3m: pd.Series) -> pd.Series:
    """Term-structure slope VIX3M / VIX (>1 = contango, <1 = backwardation).

    Both inputs are level series. Returns NaN where either input is NaN or
    non-positive; ``inf`` from a zero VIX is coerced to NaN so downstream
    rolling ops don't propagate ``inf``.
    """
    v = vix.astype(float).where(vix.astype(float) > 0.0)
    v3 = vix3m.astype(float).where(vix3m.astype(float) > 0.0)
    return (v3 / v).replace([np.inf, -np.inf], np.nan)


class VixTermStructureSlope(Factor):
    """Contango slope factor: ``VIX3M / VIX`` at ``t``.

    Reads two level series from ``bars``:
      - ``vix``   —  30-day constant-maturity VIX
      - ``vix3m`` —  93-day constant-maturity VIX (VIX3M)

    Value >1 = contango (short-vol carry expected profitable);
    value <1 = backwardation (short-vol carry expected loss).

    The strategy layer applies its own ``shift`` before entering, so
    this factor itself is *not* pre-shifted; it just reads ``t``.
    """

    name = "vix_ts_slope"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "vix" not in bars.columns or "vix3m" not in bars.columns:
            raise KeyError("VixTermStructureSlope requires 'vix' and 'vix3m' columns")
        return _slope(bars["vix"], bars["vix3m"]).rename(self.name)


class VixRollYield(Factor):
    """Simon-Campasano annualised log roll yield ``log(VIX / VIX3M)``.

    Negative under contango — that's when a *short* VIX position is
    accruing positive carry from the roll-down of the futures curve.
    This is the shape used in the original paper (they gate on ``RY <= 0``
    to open the short leg).
    """

    name = "vix_roll_yield"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "vix" not in bars.columns or "vix3m" not in bars.columns:
            raise KeyError("VixRollYield requires 'vix' and 'vix3m' columns")
        v = bars["vix"].astype(float).where(bars["vix"].astype(float) > 0.0)
        v3 = bars["vix3m"].astype(float).where(bars["vix3m"].astype(float) > 0.0)
        return np.log(v / v3).replace([np.inf, -np.inf], np.nan).rename(self.name)


__all__ = ["VixRollYield", "VixTermStructureSlope"]
