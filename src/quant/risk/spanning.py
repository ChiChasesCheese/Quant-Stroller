"""Time-series factor spanning regression — the Fama-French complement to cross-sectional F3.

:func:`quant.risk.attribute_pnl` splits a book's PnL *cross-sectionally* (Barra): each date it
regresses the cross-section of returns on exposures, and the book's "specific" is the average
residual of the names it holds. That lens is correct for a diversified book, but it **structurally
mis-attributes** a book concentrated in the extreme of a characteristic — a micro-cap sleeve
sitting at the bottom of the size distribution. The OLS cross-sectional fit weights all names
equally, so it cannot absorb the extreme tail; the pervasive tail premium then leaks into the
held names' residual and shows up as a huge (illusory) "specific". (Observed on the real zz1000
micro-cap sleeve: cross-sectional specific ~+350% that no amount of extra cross-sectional factors
would remove — see ``docs/research-log.md``.)

The honest lens for "is this book's return explained by known factors" is the **time-series**
regression of the book's realized return on factor *return* series:

    r_book,t = alpha + Σ_k beta_k · f_k,t + e_t

A high R² with an insignificant ``alpha`` means the book is *spanned* by the factors — its return
is just leveraged factor exposure, no unexplained edge. A significant ``alpha`` is the honest
residual to interrogate (and only then, after costs / OOS / a Deflated-Sharpe haircut, a candidate
for skill). This module is deliberately tiny and framework-agnostic: give it the book's return
series and a ``(dates x factors)`` return panel (e.g. Fama-French MKT/SMB/HML/MOM built from your
own universe).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class SpanningResult:
    """Time-series spanning-regression result for one book against a factor-return panel.

    Attributes:
        alpha: per-period intercept (the return the factors do not explain).
        alpha_annual: ``alpha`` scaled by ``periods_per_year`` (the headline number).
        alpha_t: t-statistic of ``alpha`` (OLS standard error). ``|t| < 2`` ⇒ not distinguishable
            from zero at ~5%.
        betas: fitted factor loadings (index = factor names).
        betas_t: t-statistics of each beta.
        r2: regression R² — the share of the book's return variance the factors explain.
        n: number of aligned observations used.
        periods_per_year: annualization factor applied to ``alpha``.
    """

    alpha: float
    alpha_annual: float
    alpha_t: float
    betas: pd.Series
    betas_t: pd.Series
    r2: float
    n: int
    periods_per_year: int

    @property
    def is_spanned(self) -> bool:
        """True when the book is statistically indistinguishable from a pure factor combo
        (``|alpha_t| < 2``): the factors explain the return, no significant residual edge."""
        # |t|<2, OR an economically negligible alpha (guards the degenerate perfect-fit case
        # where a noiseless factor combo has ~0 residual and t-stats blow up numerically).
        return bool(abs(self.alpha_t) < 2.0 or abs(self.alpha_annual) < 1e-6)

    def summary(self) -> dict[str, object]:
        """Headline numbers as a plain dict (for logging / ledger / reports)."""
        return {
            "alpha_annual": self.alpha_annual,
            "alpha_t": self.alpha_t,
            "r2": self.r2,
            "n": self.n,
            "is_spanned": self.is_spanned,
            "betas": self.betas,
        }


def spanning_regression(
    book_returns: pd.Series,
    factor_returns: pd.DataFrame,
    *,
    periods_per_year: int = 252,
    cost_per_period: pd.Series | float | None = None,
) -> SpanningResult:
    """Regress a book's realized return on factor returns; report annualized alpha, t, betas, R².

    Args:
        book_returns: the book's realized per-period return series.
        factor_returns: ``(dates x factors)`` factor *return* series (not exposures) — e.g.
            Fama-French MKT/SMB/HML/MOM built long-short from your own universe.
        periods_per_year: annualization for ``alpha`` (252 US/FX, 243 A-share, 365 crypto).
        cost_per_period: optional per-period cost drag subtracted from the book return before
            fitting (a Series aligned to ``book_returns``, or a scalar). Nets trading costs out of
            alpha so a book that only "works" gross is exposed. Betas are unchanged by a constant.

    Returns:
        A :class:`SpanningResult`. Raises ``ValueError`` if fewer than ``n_factors + 2`` aligned
        observations remain after dropping unmatched / NaN rows.
    """
    y = book_returns.astype(float)
    if cost_per_period is not None:
        y = y - cost_per_period
    y = y.rename("book")  # (re)name AFTER any cost subtraction — Series-minus-Series drops the name
    joined = pd.concat([y, factor_returns.astype(float)], axis=1, join="inner").dropna()
    factor_names = list(factor_returns.columns)
    n = len(joined)
    k = len(factor_names) + 1  # + intercept
    if n < k + 1:
        raise ValueError(
            f"spanning_regression needs at least {k + 1} aligned observations, got {n}."
        )

    yy = joined["book"].to_numpy()
    x = np.column_stack([np.ones(n), joined[factor_names].to_numpy()])
    beta, *_ = np.linalg.lstsq(x, yy, rcond=None)
    resid = yy - x @ beta
    dof = n - k
    sigma2 = float(resid @ resid) / dof
    xtx_inv = np.linalg.inv(x.T @ x)
    se = np.sqrt(np.maximum(np.diag(sigma2 * xtx_inv), 0.0))
    tss = float(((yy - yy.mean()) ** 2).sum())
    r2 = 1.0 - float(resid @ resid) / tss if tss > 0 else float("nan")

    tstat = np.divide(beta, se, out=np.zeros_like(beta), where=se > 0)
    return SpanningResult(
        alpha=float(beta[0]),
        alpha_annual=float(beta[0] * periods_per_year),
        alpha_t=float(tstat[0]),
        betas=pd.Series(beta[1:], index=factor_names),
        betas_t=pd.Series(tstat[1:], index=factor_names),
        r2=r2,
        n=n,
        periods_per_year=periods_per_year,
    )
