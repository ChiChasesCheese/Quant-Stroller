"""Market-neutral overlay helpers — is a long book's Sharpe stock-selection or net-long beta?

The A-share deployable question for the guidance-PEAD lead: its long-only Sharpe (~0.55) is part
stock-selection alpha, part un-shortable net-long market beta. You cannot short single names on
``cn.stock``, so a deployable market-neutral book hedges the WHOLE basket's beta with an
index-futures short (IF/IC/IM) — the one shortable leg — declared a ``hedge_col`` so the
single-name no-short enforce exempts it (see :func:`quant.experiment.harness.run_experiment`).

These helpers answer, on the realized return stream, "how much survives once the market beta is
removed", as pure functions of return series — no fitted hedge-ratio search, no peeking:

* :func:`beta_decompose` — OLS ``book ~ a + b·mkt``; reports beta, annualized alpha, R², and the
  beta-stripped residual Sharpe (``book - b·mkt``).
* :func:`dollar_neutral_overlay` — the pre-registered hedge: short one unit of the index per unit
  of gross long (``book - hedge``). Zeroes a pure-beta book, keeps a pure-alpha book untouched.
* :func:`rolling_beta_overlay` — a strictly causal beta-neutral variant (report-only): hedge with
  yesterday's rolling beta, so no future information leaks into an earlier hedged value.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = [
    "ann_sharpe",
    "beta_decompose",
    "dollar_neutral_overlay",
    "rolling_beta_overlay",
]

# A-share trading days per year (matches quant.core.clock.daily_periods_per_year for the SSE
# calendar) — the annualization used across the guidance-PEAD probes.
CN_PERIODS_PER_YEAR = 243.0


def ann_sharpe(ret: pd.Series, periods_per_year: float = CN_PERIODS_PER_YEAR) -> float:
    """Annualized Sharpe of a return series (population std; NaN-safe, 0 if degenerate)."""
    r = pd.Series(ret).dropna()
    sd = float(r.std(ddof=0))
    if sd <= 0 or len(r) < 2:
        return float("nan")
    return float(r.mean()) / sd * float(np.sqrt(periods_per_year))


def _aligned(a: pd.Series, b: pd.Series) -> tuple[pd.Series, pd.Series]:
    x, y = pd.Series(a).align(pd.Series(b), join="inner")
    m = x.notna() & y.notna()
    return x[m], y[m]


def beta_decompose(
    book_ret: pd.Series,
    mkt_ret: pd.Series,
    periods_per_year: float = CN_PERIODS_PER_YEAR,
) -> dict[str, float]:
    """OLS-decompose a book's returns into market beta + orthogonal residual.

    Fits ``book = a + b·mkt`` on the overlapping finite index and returns:
    ``beta`` (b), ``alpha_ann`` (intercept a annualized), ``r2``, ``corr``, and ``resid_sharpe``
    — the annualized Sharpe of the beta-stripped stream ``book - b·mkt`` (the deployable
    market-neutral component; keeps alpha, sheds beta). All degenerate cases return NaN fields.
    """
    x, y = _aligned(book_ret, mkt_ret)
    if len(x) < 3 or float(y.var(ddof=0)) <= 0.0:
        nan = float("nan")
        return {"beta": nan, "alpha_ann": nan, "r2": nan, "corr": nan, "resid_sharpe": nan}
    cov = float(np.cov(x.to_numpy(), y.to_numpy(), ddof=0)[0, 1])
    var_m = float(y.var(ddof=0))
    beta = cov / var_m
    alpha = float(x.mean()) - beta * float(y.mean())
    corr = float(np.corrcoef(x.to_numpy(), y.to_numpy())[0, 1])
    stripped = x - beta * y
    return {
        "beta": beta,
        "alpha_ann": alpha * periods_per_year,
        "r2": corr * corr,
        "corr": corr,
        "resid_sharpe": ann_sharpe(stripped, periods_per_year),
    }


def dollar_neutral_overlay(book_ret: pd.Series, hedge_ret: pd.Series) -> pd.Series:
    """Pre-registered hedge: short one unit of the index-futures leg per unit gross long.

    ``book_ret`` is the long basket's return on capital (gross ~1); shorting an equal notional of
    the hedge instrument nets ``book_ret - hedge_ret`` on that capital (futures post margin only,
    so no extra capital is consumed — the classic beta overlay). No fitted ratio, no peeking.
    """
    x, y = _aligned(book_ret, hedge_ret)
    return (x - y).rename("hedged")


def rolling_beta_overlay(
    book_ret: pd.Series,
    hedge_ret: pd.Series,
    *,
    window: int = 252,
    min_periods: int = 60,
) -> pd.Series:
    """Causal beta-neutral overlay (report-only): hedge with YESTERDAY's rolling beta.

    ``hedged_t = book_t - beta_{t-1}·hedge_t`` where ``beta_{t-1}`` is the rolling
    cov/var over the trailing ``window`` observations ending at ``t-1`` (``shift(1)`` — strictly
    causal, so a later observation never revises an earlier hedged value). Dates before
    ``min_periods`` of history are dropped (no beta yet).
    """
    x, y = _aligned(book_ret, hedge_ret)
    cov = x.rolling(window, min_periods=min_periods).cov(y)
    var_m = y.rolling(window, min_periods=min_periods).var()
    beta = (cov / var_m.replace(0.0, np.nan)).shift(1)
    return (x - beta * y).dropna().rename("hedged")
