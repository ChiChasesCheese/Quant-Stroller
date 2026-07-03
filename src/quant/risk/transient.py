"""Transient-factor / regime-driver detector (Citadel-PRD F5, final feature).

When a new structural driver emerges, Citadel fits an *orthogonal* factor and admits it only if
it explains *new* variance. This is a lightweight version: take the F1 residual (specific)
returns, find their leading principal component IN-SAMPLE — a candidate common driver the
current factor set misses — and admit it ONLY if that direction explains materially more
variance OUT-OF-SAMPLE than a random direction would. The in-sample-fit / out-of-sample-confirm
split is exactly what stops PCA from "discovering" structure in pure noise.

The candidate is returned as a :class:`TransientFactor` whose ``exposures`` panel drops straight
into :class:`quant.risk.FactorModel` / :func:`quant.risk.factor_neutralize` alongside the
existing factors.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.risk.factor_model import FactorModel
from quant.risk.neutralize import neutralize_panel


@dataclass(frozen=True)
class TransientFactor:
    """A newly-detected common driver, orthogonal (in-sample) to the existing factors.

    Attributes:
        name: factor name.
        exposures: ``(dates x names)`` constant loadings, ready for ``FactorModel``.
        loadings: ``names -> loading`` (unit-norm), the residual PC direction.
        oos_explained: fraction of out-of-sample residual variance this direction explains.
        baseline: the random-direction reference (``1/n_names``); admission needs a margin over it.
    """

    name: str
    exposures: pd.DataFrame
    loadings: pd.Series
    oos_explained: float
    baseline: float


def residual_returns(returns: pd.DataFrame, model: FactorModel) -> pd.DataFrame:
    """Specific (idiosyncratic) returns — returns with the model's factors projected out.

    Reuses :func:`quant.risk.neutralize.neutralize_panel` (no intercept): a per-date
    cross-sectional residual of returns on the model's exposures.
    """
    return neutralize_panel(returns, model.exposures, add_intercept=False)


def _explained_fraction(resid: pd.DataFrame, loadings: np.ndarray) -> float:
    """Fraction of residual variance the ``loadings`` direction captures over ``resid``."""
    mat = resid.to_numpy(dtype=float)
    mask = np.isfinite(mat).all(axis=1)
    m = mat[mask]
    if m.shape[0] == 0:
        return 0.0
    proj = m @ loadings  # candidate factor return per date
    total = float(np.sum(m * m))
    return float(np.sum(proj * proj) / total) if total > 0 else 0.0


def propose_transient_factor(
    returns: pd.DataFrame,
    model: FactorModel,
    *,
    name: str = "transient",
    split: float = 0.6,
    min_oos_ratio: float = 2.5,
    min_oos: float = 0.03,
) -> TransientFactor | None:
    """Detect an emerging common driver in the residuals; admit it only if it holds up OOS.

    Args:
        returns: ``(dates x names)`` returns.
        model: the fitted :class:`FactorModel` whose factors define "already explained."
        name: name for the proposed factor.
        split: fraction of dates used in-sample to fit the candidate direction.
        min_oos_ratio: admit only if the OOS explained fraction exceeds this multiple of the
            random-direction baseline (``1/n_names``).
        min_oos: an absolute floor on the OOS explained fraction.

    Returns:
        A :class:`TransientFactor` if a persistent driver is found, else ``None``.
    """
    resid = residual_returns(returns, model)
    # Drop names with no residual at all (never had exposure): otherwise a single all-NaN
    # column would wipe every row under the `how="any"` row-drop below and kill detection.
    resid = resid.dropna(axis=1, how="all")
    names = list(resid.columns)
    n = len(names)
    if n == 0:
        return None

    cut = int(len(resid) * split)
    r_in = resid.iloc[:cut].dropna(axis=0, how="any")
    r_out = resid.iloc[cut:]
    if len(r_in) < n + 1:
        return None

    # Leading principal component of the in-sample residuals = candidate common driver.
    cov = np.cov(r_in.to_numpy(dtype=float), rowvar=False)
    _eigvals, eigvecs = np.linalg.eigh(cov)  # ascending; take the top eigenvector
    loadings = eigvecs[:, -1]
    loadings = loadings / np.linalg.norm(loadings)

    baseline = 1.0 / n
    oos = _explained_fraction(r_out, loadings)
    if oos < min_oos or oos < min_oos_ratio * baseline:
        return None

    # Report loadings/exposures over ALL returns columns (dropped names get 0 loading), so the
    # exposure panel stays shape-compatible with the returns and drops straight into FactorModel.
    load_s = pd.Series(loadings, index=names).reindex(returns.columns).fillna(0.0)
    exposures = pd.DataFrame(
        np.tile(load_s.to_numpy(), (len(returns), 1)),
        index=returns.index,
        columns=returns.columns,
    )
    return TransientFactor(
        name=name,
        exposures=exposures,
        loadings=load_s,
        oos_explained=oos,
        baseline=baseline,
    )
