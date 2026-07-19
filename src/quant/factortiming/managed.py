"""Managed (factor-timing) portfolio construction — the paper's key reframing.

A *managed portfolio* multiplies a zero-cost factor return ``F_{k,t}`` by a lagged,
standardised predictor ``X_{j,k,t-1}``: ``G_{k,j,t} = X_{j,k,t-1} · F_{k,t}``. Its
unconditional expected return is ``Cov(X_{j,k}, F_k)`` — positive exactly when the
predictor forecasts the factor. Stacking all K factors x J predictors turns the
dynamic time-series timing problem into a *static* cross-sectional mean-variance
problem over KJ assets (Brandt & Santa-Clara 2006; Lehnherr-Mehta-Nagel 2025).

Including a **constant predictor** (``X ≡ 1``) makes ``G = F``, so the raw factors
themselves sit inside the optimisation universe and can be left unpenalised by the
weight shrinkage (:mod:`quant.factortiming.shrinkage`)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

CONST_PREDICTOR = "const"


@dataclass(frozen=True)
class ManagedPortfolios:
    """The managed-return matrix plus the bookkeeping needed to rotate weights back.

    - ``returns`` — ``date x (K·J)`` managed returns ``G``.
    - ``predictor_lagged`` — ``date x (K·J)`` the lagged predictor value driving each
      managed column (the ``X_{t-1}`` used to collapse weights to per-factor exposures).
    - ``factor_index`` — length-KJ map from managed column to its parent factor (0..K-1).
    - ``free_mask`` — length-KJ, True where the column is a raw factor (const predictor).
    - ``factor_names`` / ``columns`` — labels for the K factors and KJ managed columns.
    """

    returns: pd.DataFrame
    predictor_lagged: pd.DataFrame
    factor_index: np.ndarray
    free_mask: np.ndarray
    factor_names: list[str]
    columns: list[str]

    @property
    def n_factors(self) -> int:
        return len(self.factor_names)


def build_managed(
    factors: pd.DataFrame,
    predictors: dict[str, pd.DataFrame],
    *,
    lag: int = 1,
) -> ManagedPortfolios:
    """Build managed portfolios from a factor panel and named predictor panels.

    ``factors`` is ``date x factor``; each value of ``predictors`` is a ``date x factor``
    panel of *contemporaneous* standardised predictor values (as known at end of month
    ``t``). This function applies the causal ``lag`` (default 1): the managed return at
    ``t`` uses the predictor value at ``t-1``. A constant predictor is prepended
    automatically, so the raw factors are always in the universe.

    Rows with any missing managed value (e.g. the leading ``lag`` months, or a
    predictor's warm-up) are dropped so the downstream covariance stays clean."""
    if factors.empty:
        raise ValueError("factors panel is empty")
    factor_names = list(factors.columns)
    # const first, then the caller's predictors in insertion order
    pred_names = [CONST_PREDICTOR, *predictors.keys()]

    ret_cols: dict[str, pd.Series] = {}
    lag_cols: dict[str, pd.Series] = {}
    factor_index: list[int] = []
    free_mask: list[bool] = []
    columns: list[str] = []

    for k, fname in enumerate(factor_names):
        f = factors[fname]
        for pname in pred_names:
            col = f"{fname}__{pname}"
            if pname == CONST_PREDICTOR:
                x_lag = pd.Series(1.0, index=factors.index)
                is_free = True
            else:
                panel = predictors[pname]
                if fname not in panel.columns:
                    continue
                x_lag = panel[fname].reindex(factors.index).shift(lag)
                is_free = False
            ret_cols[col] = x_lag * f
            lag_cols[col] = x_lag
            factor_index.append(k)
            free_mask.append(is_free)
            columns.append(col)

    returns = pd.DataFrame(ret_cols)[columns]
    predictor_lagged = pd.DataFrame(lag_cols)[columns]
    mask = returns.notna().all(axis=1)
    returns = returns.loc[mask]
    predictor_lagged = predictor_lagged.loc[mask]

    return ManagedPortfolios(
        returns=returns,
        predictor_lagged=predictor_lagged,
        factor_index=np.asarray(factor_index, dtype=int),
        free_mask=np.asarray(free_mask, dtype=bool),
        factor_names=factor_names,
        columns=columns,
    )
