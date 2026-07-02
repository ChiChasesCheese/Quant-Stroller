"""VIX term-structure timing — a single-signal risk-on/risk-off overlay.

The ratio ``VIX3M / VIX`` (:func:`quant.macro.indicators.vol_term_structure`) is a
FORWARD-looking risk read: > 1 means far-dated implied vol trades richer than the
near, the calm ``contango`` regime; < 1 means the near-term spikes above the far
(``backwardation``), a stress tell that historically precedes the deepest equity
drawdowns. This module wraps that ratio into a directly-tradeable timing signal
(1 = long the risk asset, 0 = flat) with a single tunable threshold.

Compared to the two already-committed VIX overlays:

* :func:`variance_risk_premium` (used by ``research/vrp_timing_e2e.py``) reads the
  IMPLIED-minus-REALIZED wedge. It reacts *after* the market has already realized
  vol — a coincident-to-lagging read.
* Moreira-Muir volatility-managed exposure (rejected as PR #45 / :file:`research/BACKLOG.md`)
  scales the book by realized vol. It also lags realized moves and, per the
  rejected PR, hurt 2008 and 2022.

The term-structure ratio uses only OPTION-implied levels at two maturities, so
its inflection can lead realized vol. The signal is intentionally binary — the
overlay's promise is drawdown reduction, not smooth vol targeting.

All series are strictly causal here (rolling means / lags applied inside), but
callers who route through :func:`quant.experiment.harness.run_experiment` get an
extra one-bar shift from the engine — the returned weights are the intended
position for bar ``t``, to be executed at ``t+1``.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor
from quant.macro.indicators import vol_term_structure


class VolTermStructureSignal(Factor):
    """Binary risk-on flag from the ``far / near`` implied-vol ratio.

    ``compute(bars)`` reads a single ``vix_ratio`` column (already computed by the
    caller, since the ratio spans two macro series and a :class:`Factor` operates
    on a single bars frame). Set ``smooth`` to average the ratio over ``smooth``
    prior bars before thresholding — damps single-day whipsaws when the market
    briefly kisses backwardation.
    """

    def __init__(self, threshold: float = 1.0, smooth: int = 1) -> None:
        if smooth < 1:
            raise ValueError("smooth must be >= 1")
        self.threshold = float(threshold)
        self.smooth = int(smooth)
        self.name = f"vol_ts_timing_{threshold:g}_{smooth}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "vix_ratio" not in bars.columns:
            raise KeyError("bars must include a 'vix_ratio' column (VIX3M / VIX)")
        r = bars["vix_ratio"]
        if self.smooth > 1:
            r = r.rolling(self.smooth, min_periods=1).mean()
        # NaN in the ratio (leading warm-up) -> flat, not a spurious long.
        flag = (r >= self.threshold).astype(float)
        flag = flag.where(r.notna(), 0.0)
        return flag


def vix_ratio(vix: pd.Series, vix3m: pd.Series) -> pd.Series:
    """Aligned ``VIX3M / VIX`` ratio; thin wrapper over :func:`vol_term_structure`.

    Returned index is the intersection of the two inputs (inner join). Callers
    typically forward-fill onto the trading calendar of the asset being timed.
    """
    v = vix.dropna()
    v3 = vix3m.dropna()
    return vol_term_structure(v, v3).dropna()


def timing_weights(
    ratio: pd.Series,
    columns: list[str],
    *,
    threshold: float = 1.0,
    smooth: int = 1,
    gross: float = 1.0,
) -> pd.DataFrame:
    """Broadcast the binary contango flag across an asset basket, weight-normalized.

    Returns a ``(date, asset)`` weight panel: on days the ratio (optionally
    smoothed) is at or above ``threshold`` every asset is held at weight
    ``gross / len(columns)`` (equal-weight basket at total gross ``gross``,
    default 1.0), otherwise every asset is 0. Weights are the ``intended`` signal
    at bar ``t`` — the run_experiment engine adds the causal one-bar lag. Since
    ``run_experiment`` sums ``w * r`` across assets, this scaling keeps the
    long-basket leg dollar-neutral instead of silently N-times-levered.
    """
    if smooth < 1:
        raise ValueError("smooth must be >= 1")
    if not columns:
        raise ValueError("columns must be non-empty")
    r = ratio if smooth == 1 else ratio.rolling(smooth, min_periods=1).mean()
    per_asset = gross / len(columns)
    flag = (r >= threshold).astype(float).where(r.notna(), 0.0) * per_asset
    return pd.DataFrame({c: flag for c in columns})
