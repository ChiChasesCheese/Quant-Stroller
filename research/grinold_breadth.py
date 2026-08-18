"""The Fundamental Law of Active Management (Grinold-Kahn) and its estimators.

``IR = TC · IC · √Breadth`` — the math case behind combining many weak, low-correlation
signals (the Citadel / WorldQuant breadth philosophy). Three pieces:

- :func:`information_coefficient` — forecasting skill: the cross-sectional correlation of a
  forecast against the subsequently realized return, averaged over dates.
- :func:`transfer_coefficient` — implementation efficiency: how much of the *ideal*
  (unconstrained) portfolio survives real-world constraints, as a risk-space correlation
  between the held and ideal active weights (Clarke-de Silva-Thorley 2002). 1 = constraints
  only rescaled the book, 0 = they destroyed the alpha alignment.
- :func:`fundamental_law` — combine them into the achievable information ratio.

This is the *theoretical* decomposition; the *realized* tracking-error IR lives in
``backtest.benchmark.information_ratio``.

Formerly ``quant.alpha.breadth`` — moved out of ``src/`` in qs-6yyk.13 (0 src importers, only
consumer is ``research/grinold_pipeline_e2e.py``, no ledger family).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def information_coefficient(
    forecasts: pd.DataFrame, realized: pd.DataFrame, *, method: str = "pearson"
) -> float:
    """Mean cross-sectional Information Coefficient between forecasts and realized returns.

    Both are ``(dates x names)`` panels. Each date's IC is the correlation across names of the
    forecast with the realized return; the result is the average over dates. ``method="spearman"``
    ranks each row first (rank-IC, robust to nonlinear-but-monotone forecasts). Dates with fewer
    than two well-defined names — or a constant row, whose correlation is undefined — are skipped.
    Returns ``NaN`` if no date is usable."""
    f, r = forecasts.align(realized, join="inner")
    if method == "spearman":
        f = f.rank(axis=1)
        r = r.rank(axis=1)
    elif method != "pearson":
        raise ValueError(f"method must be 'pearson' or 'spearman', got {method!r}")
    ics: list[float] = []
    for date in f.index:
        a = f.loc[date]
        b = r.loc[date]
        mask = a.notna() & b.notna()
        if int(mask.sum()) < 2:
            continue
        av = a[mask].to_numpy(dtype=float)
        bv = b[mask].to_numpy(dtype=float)
        if av.std() == 0.0 or bv.std() == 0.0:
            continue
        c = float(np.corrcoef(av, bv)[0, 1])
        if np.isfinite(c):
            ics.append(c)
    return float(np.mean(ics)) if ics else float("nan")


def transfer_coefficient(actual: pd.Series, ideal: pd.Series, cov: pd.DataFrame) -> float:
    """Transfer coefficient: the risk-space correlation between the held and ideal active books.

    ``TC = (aᵀΣw) / (√(aᵀΣa)·√(wᵀΣw))`` — the cosine of the held weights ``a`` and the ideal
    (unconstrained) weights ``w`` in the covariance inner product. Constraints that only rescale
    the ideal book leave ``TC = 1`` (no alpha lost); a book risk-orthogonal to the ideal gives
    ``TC = 0``. Returns ``NaN`` if either book carries no risk under ``cov``."""
    cols = cov.columns
    a = actual.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    w = ideal.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    sigma = cov.to_numpy(dtype=float)
    num = float(a @ sigma @ w)
    da = float(np.sqrt(max(a @ sigma @ a, 0.0)))
    dw = float(np.sqrt(max(w @ sigma @ w, 0.0)))
    if da <= 0.0 or dw <= 0.0:
        return float("nan")
    return float(np.clip(num / (da * dw), -1.0, 1.0))


def fundamental_law(ic: float, breadth: float, *, transfer_coefficient: float = 1.0) -> float:
    """Achievable information ratio ``IR = TC · IC · √Breadth`` (Grinold-Kahn).

    ``ic`` is the per-bet information coefficient, ``breadth`` the number of independent bets per
    year, and ``transfer_coefficient`` the implementation efficiency (1.0 = frictionless, the
    classic two-term law). Quadrupling breadth doubles the IR; a zero transfer coefficient erases
    it entirely no matter the skill."""
    if breadth < 0.0:
        raise ValueError(f"breadth must be non-negative, got {breadth}")
    return float(transfer_coefficient * ic * np.sqrt(breadth))
