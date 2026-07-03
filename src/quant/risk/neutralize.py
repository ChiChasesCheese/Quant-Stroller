"""Multi-factor cross-sectional neutralization — the F1 ``construct=`` hook.

Strips a signal's or a book's exposure to a set of factors, per date, via an OLS residual
``e = y - X (X'X)^-1 X' y``. Because the residual is orthogonal to every column of the design
``X``, a neutralized book has *exactly* zero net exposure to each factor (and, when an
intercept is included, zero net dollar exposure). This is the machinery for "keep only the
idiosyncratic bets."

``neutralize_panel`` is the reusable transform; ``factor_neutralize`` wraps it as a
:data:`~quant.core.market_structure.ConstructFn` so it plugs into ``run_experiment(construct=)``
and composes with the signal exactly like the market-structure constructor. Operating strictly
within a single date, it is causal (and the truncation gate would catch any leak).
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.core.market_structure import ConstructFn


def neutralize_panel(
    panel: pd.DataFrame,
    exposures: Mapping[str, pd.DataFrame],
    *,
    add_intercept: bool = True,
) -> pd.DataFrame:
    """Per-date cross-sectional residual of ``panel`` on the ``exposures`` design.

    For each date, regress the panel's cross-section on all factor exposures (plus an
    intercept unless ``add_intercept=False``) and return the residual. Names missing in
    ``panel`` or in *any* exposure on a date are excluded from that date's fit and returned
    as NaN; a date with too few usable names to identify the regressors is returned all-NaN.

    Args:
        panel: ``(dates x names)`` values to neutralize (a signal, score, or weight book).
        exposures: ``{factor: (dates x names)}`` exposure panels, reindexed onto ``panel``.
        add_intercept: include a constant column (also removes the cross-sectional mean →
            dollar-neutral when applied to weights).
    """
    factor_names = list(exposures)
    if not factor_names:
        raise ValueError("need at least one factor to neutralize against")
    aligned = {
        f: exposures[f].reindex(index=panel.index, columns=panel.columns) for f in factor_names
    }
    n_reg = len(factor_names) + (1 if add_intercept else 0)

    out = pd.DataFrame(np.nan, index=panel.index, columns=panel.columns)
    cols = panel.columns
    for ts in panel.index:
        y = panel.loc[ts]
        expo = np.column_stack([aligned[f].loc[ts].to_numpy(dtype=float) for f in factor_names])
        mask = y.notna().to_numpy() & np.isfinite(expo).all(axis=1)
        if int(mask.sum()) <= n_reg:
            continue
        yv = y.to_numpy(dtype=float)[mask]
        design = expo[mask]
        if add_intercept:
            design = np.column_stack([np.ones(design.shape[0]), design])
        coef, *_ = np.linalg.lstsq(design, yv, rcond=None)
        resid = yv - design @ coef
        out.loc[ts, cols[mask]] = resid
    return out


def factor_neutralize(
    exposures: Mapping[str, pd.DataFrame],
    *,
    add_intercept: bool = True,
) -> ConstructFn:
    """A ``construct=`` hook that makes a weight book neutral to ``exposures``.

    The returned ``(weights, bundle) -> weights`` residualizes the weight book against the
    factors each date, so the result has zero net exposure to every factor (``B'w = 0``) — and
    zero net dollar exposure with the default intercept. Non-held names (NaN weights) are
    treated as 0 so they count as valid zero-weight points in the projection; degenerate dates
    (too few names) collapse to a flat book (all-zero) rather than NaN.
    """

    def construct(weights: pd.DataFrame, bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
        resid = neutralize_panel(weights.fillna(0.0), exposures, add_intercept=add_intercept)
        return resid.reindex(index=weights.index, columns=weights.columns).fillna(0.0)

    return construct
