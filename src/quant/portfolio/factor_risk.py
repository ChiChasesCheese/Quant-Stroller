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

import numpy as np
import pandas as pd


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
