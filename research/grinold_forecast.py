"""Turn a raw signal into an expected-return forecast — Grinold's refinement rule.

"Alpha is volatility times IC times score" (Grinold-Kahn, *Active Portfolio Management*): a
refined forecast of residual return is

    alpha_i = vol_i · IC · z_i

where ``z`` is the cross-sectionally standardized signal (unit dispersion), ``IC`` the
forecasting skill (see :func:`research.grinold_breadth.information_coefficient`), and ``vol`` the
asset's volatility. It is the bridge from a raw score to a return forecast a mean-variance or
Kelly optimizer can consume: skill (IC) and volatility scale the bet, the standardized score
sets the cross-sectional tilt. With ``IC = 0`` the forecast is flat — no skill, no view.

Formerly ``quant.alpha.forecast`` — moved out of ``src/`` in qs-6yyk.13 (0 src importers, only
consumer is ``research/grinold_pipeline_e2e.py``, no ledger family).
"""

from __future__ import annotations

import pandas as pd

_EPS = 1e-12


def grinold_forecast(
    scores: pd.DataFrame, *, ic: float, vol: pd.Series | pd.DataFrame
) -> pd.DataFrame:
    """Grinold expected-return forecast ``alpha = vol · IC · zscore(scores)``.

    ``scores`` is a ``(dates x names)`` raw-signal panel, standardized cross-sectionally per date
    (demean, divide by the row's population std) so only the relative ranking matters. ``ic`` is
    the (scalar) information coefficient and ``vol`` the per-name volatility — a Series (constant
    through time) or a ``(dates x names)`` panel (time-varying). A row with no cross-sectional
    dispersion yields a flat (zero) forecast rather than NaNs."""
    mean = scores.mean(axis=1)
    std = scores.std(axis=1, ddof=0)
    z = scores.sub(mean, axis=0).div(std.where(std > _EPS), axis=0).fillna(0.0)
    if isinstance(vol, pd.Series):
        scaled = z.mul(vol, axis=1)
    else:
        scaled = z.mul(vol.reindex(index=z.index, columns=z.columns))
    return scaled * ic
