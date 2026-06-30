"""Factor / beta neutralization — keep the idiosyncratic, hedge out the broad factor.

Citadel's portfolio-construction goal is to maximize *idiosyncratic* (stock-selection)
return while neutralizing broad systematic factor exposure — market beta, size, momentum
— typically hedged via an index/ETF/futures overlay. These helpers do the return-stream
version of that: estimate a stream's trailing beta to a factor and subtract the
factor-mimicking component, leaving the residual (idiosyncratic) return.

Both are strictly CAUSAL: the beta used on day t is estimated from a trailing window
through t-1 (lagged one day), so a factor move on day t cannot retroactively change the
hedge applied to day t. Inputs are plain return Series sharing a Date index.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class FactorExposure:
    """A return stream's risk decomposed into multi-factor exposures + the idiosyncratic part.

    ``betas`` are the regression loadings (one per factor); ``alpha`` is the intercept (the
    average return unexplained by the factors); ``r_squared`` is the systematic fraction of
    variance; ``idio_vol`` is the residual (stock-selection) volatility and ``total_vol`` the
    stream's own volatility — Citadel maximizes idiosyncratic risk, so ``idio_vol`` relative
    to ``total_vol`` (and a low ``r_squared``) is the goal.
    """

    betas: pd.Series
    alpha: float
    r_squared: float
    idio_vol: float
    total_vol: float

    def summary(self) -> dict[str, Any]:
        return {
            "betas": self.betas.to_dict(),
            "alpha": self.alpha,
            "r_squared": self.r_squared,
            "idio_vol": self.idio_vol,
            "total_vol": self.total_vol,
        }


def factor_exposures(returns: pd.Series, factors: pd.DataFrame) -> FactorExposure:
    """Decompose a return stream's risk into multi-factor exposures + idiosyncratic residual.

    Runs an OLS regression of ``returns`` on the ``factors`` panel (with an intercept) and
    reports the factor loadings (betas), the intercept (alpha), the systematic fraction R^2,
    and the idiosyncratic vs total volatility. This is the central-risk view Citadel runs over
    every pod — how much of the book's risk is explained by market / size / momentum / value /
    quality factors vs genuine stock selection. A pure cross-sectional diagnostic over the
    rows it is given (pass a trailing slice to keep a backtest causal); NaNs are dropped pairwise.
    """
    aligned = pd.concat([returns.rename("_y"), factors], axis=1).dropna()
    y = aligned["_y"].to_numpy(dtype=float)
    f = aligned.drop(columns="_y")
    x = np.column_stack([np.ones(len(f)), f.to_numpy(dtype=float)])  # intercept + factors
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    fitted = x @ coef
    residual = y - fitted
    ss_res = float(residual @ residual)
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0.0 else 0.0
    # in-sample OLS with an intercept has R^2 in [0, 1]; clamp away float-noise excursions
    # (a near-constant return stream makes ss_tot ~ 1e-35 and the ratio blow past the bounds).
    r_squared = min(max(r_squared, 0.0), 1.0)
    return FactorExposure(
        betas=pd.Series(coef[1:], index=f.columns),
        alpha=float(coef[0]),
        r_squared=float(r_squared),
        idio_vol=float(residual.std(ddof=0)),
        total_vol=float(y.std()),
    )


def rolling_beta(returns: pd.Series, factor: pd.Series, *, window: int) -> pd.Series:
    """Causal trailing beta of ``returns`` on ``factor`` (``Cov / Var`` over ``window``).

    The beta dated t is estimated from the ``window`` observations ending at t and then
    lagged one day, so it is knowable before day t's returns print. A window with zero
    factor variance yields NaN (no identifiable beta) rather than a divide-by-zero."""
    f = factor.reindex(returns.index)
    cov = returns.rolling(window, min_periods=window).cov(f)
    var = f.rolling(window, min_periods=window).var()
    beta = cov / var.replace(0.0, np.nan)
    return beta.shift(1)


def beta_hedge(returns: pd.Series, factor: pd.Series, *, window: int) -> pd.Series:
    """The factor-neutralized (residual) return stream: ``returns - beta_{t-1} * factor_t``.

    Subtracts the part of each day's return explained by the factor at the stream's own
    trailing beta — the return-stream analog of overlaying a short index/futures hedge
    sized to the book's beta. The result has a net factor exposure near zero, isolating
    the idiosyncratic return. Causal (the beta is lagged one day)."""
    f = factor.reindex(returns.index)
    return returns - rolling_beta(returns, factor, window=window) * f
