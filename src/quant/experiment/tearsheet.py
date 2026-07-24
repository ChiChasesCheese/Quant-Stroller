"""tearsheet — the ONE standardized strategy report, benchmark-relative by construction (qs-kuuy).

A hedge-fund-grade strategy report is not a Sharpe number. Institutional practice (GIPS: an
appropriate benchmark for EVERY composite; ~89% of allocators use multiple risk-adjusted
measures specifically to separate genuine alpha from beta / systematic-factor exposure) demands
the WHOLE set, and — the point of this module — the BENCHMARK-RELATIVE half is mandatory, not
optional. This repo has already been fooled by an absolute Sharpe that was mostly market beta
(a long-only A-share book reporting 0.40 "Sharpe" whose alpha-over-market was a different, and
in places negative, number). :func:`strategy_tearsheet` makes that trap UNCONSTRUCTIBLE:
``benchmark`` is a required argument, so alpha / beta / information-ratio are always on record.

Standard set (stable — do not silently drop or re-parametrise a field; changing it changes the
comparability of every report):

- **return**: ``cagr``
- **risk**: ``ann_vol``, ``max_drawdown``, ``var_95``, ``cvar_95`` (tail / expected shortfall)
- **risk-adjusted (absolute)**: ``sharpe``, ``sortino``, ``calmar``
- **benchmark-relative (MANDATORY)**: ``beta``, ``alpha_ann``, ``information_ratio``,
  ``alpha_sharpe``, ``correlation``
- **honesty**: ``n_trials``, ``n_obs`` (the Deflated-Sharpe multiple-testing count travels WITH
  the report — a Sharpe with no ``n_trials`` is not a result here)

Reuses :func:`quant.backtest.metrics.compute_metrics` for the absolute risk-adjusted set (the
repo's tested definitions); quantstats is available for the human HTML tearsheet (presentation),
kept out of this deterministic gate path on purpose.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import final

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.audit import GateResult, Severity


@final
@dataclass(frozen=True, slots=True)
class Tearsheet:
    """The standardized, benchmark-relative strategy report. Every field is required — an
    incomplete report is not comparable and is not a report."""

    family: str
    benchmark_name: str
    periods_per_year: int
    n_obs: int
    n_trials: int
    # return / risk
    cagr: float
    ann_vol: float
    max_drawdown: float
    var_95: float  # daily 95% Value-at-Risk (a negative number = loss)
    cvar_95: float  # 95% Conditional VaR / expected shortfall
    # risk-adjusted (absolute — INCLUDES beta)
    sharpe: float
    sortino: float
    calmar: float
    # benchmark-relative (the alpha/beta separation — mandatory)
    beta: float
    alpha_ann: float
    information_ratio: float  # Sharpe of the ACTIVE return (returns - benchmark), standard IR
    alpha_sharpe: float  # Sharpe of the RESIDUAL (returns - beta*benchmark) — idiosyncratic alpha
    correlation: float

    @property
    def beta_dominated(self) -> bool:
        """True when the absolute Sharpe is mostly market beta — the idiosyncratic residual
        (``returns - beta*benchmark``, which removes the FITTED beta exposure at any leverage)
        keeps less than half of it. Uses the residual, NOT the raw alpha-over-benchmark: a
        1.5x-levered index has a fine information ratio (its 0.5x active leg is still beta) but
        zero residual alpha. This is the single flag that catches the 0.40-Sharpe-is-beta trap."""
        return self.sharpe > 0.05 and self.alpha_sharpe < 0.5 * self.sharpe

    def summary(self) -> dict[str, float | str | int | bool]:
        return {
            "family": self.family,
            "benchmark": self.benchmark_name,
            "cagr": round(self.cagr, 4),
            "ann_vol": round(self.ann_vol, 4),
            "sharpe": round(self.sharpe, 3),
            "sortino": round(self.sortino, 3),
            "calmar": round(self.calmar, 3),
            "max_drawdown": round(self.max_drawdown, 4),
            "var_95": round(self.var_95, 4),
            "cvar_95": round(self.cvar_95, 4),
            "beta": round(self.beta, 3),
            "alpha_ann": round(self.alpha_ann, 4),
            "information_ratio": round(self.information_ratio, 3),
            "alpha_sharpe": round(self.alpha_sharpe, 3),
            "correlation": round(self.correlation, 3),
            "n_trials": self.n_trials,
            "n_obs": self.n_obs,
            "beta_dominated": self.beta_dominated,
        }


def _sharpe(r: pd.Series, ppy: int) -> float:
    r = r.dropna()
    if len(r) < 2 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def strategy_tearsheet(
    returns: pd.Series,
    *,
    benchmark: pd.Series,
    family: str = "",
    benchmark_name: str = "benchmark",
    periods_per_year: int = 252,
    n_trials: int = 1,
    risk_free: float = 0.0,
) -> Tearsheet:
    """Compute THE standardized report. ``benchmark`` is REQUIRED — there is no path to a report
    without the alpha/beta separation, by design. ``returns`` and ``benchmark`` are per-period
    return series; they are inner-joined on their common dates before any statistic is computed.

    ``n_trials`` (the honest Deflated-Sharpe multiple-testing count) travels with the report so a
    Sharpe is never quoted without the campaign size that earned it."""
    df = pd.concat({"r": returns, "b": benchmark}, axis=1).dropna()
    if len(df) < 2:
        raise ValueError("need >=2 aligned (returns, benchmark) observations for a report")
    r, b = df["r"], df["b"]
    n = len(r)

    m = compute_metrics((1.0 + r).cumprod(), periods_per_year=periods_per_year, risk_free=risk_free)
    ann_vol = float(r.std() * np.sqrt(periods_per_year))
    var_95 = float(np.quantile(r, 0.05))
    cvar_95 = float(r[r <= var_95].mean()) if (r <= var_95).any() else var_95

    # benchmark-relative: OLS returns ~ alpha + beta*benchmark
    var_b = float(b.var())
    beta = float(np.cov(r, b)[0, 1] / var_b) if var_b > 0 else 0.0
    alpha_ann = float((r.mean() - beta * b.mean()) * periods_per_year)
    information_ratio = _sharpe(r - b, periods_per_year)  # IR = Sharpe of the active return
    # appraisal ratio = alpha / idiosyncratic risk. The OLS residual (r - alpha - beta*b) is
    # orthogonal to the benchmark; its vol is the tracking error. A Sharpe of the residual would
    # be scale-invariant (a 1.5x-levered index's leftover 0.5x leg keeps the index Sharpe) — the
    # appraisal ratio does not: pure beta carries ~0 idiosyncratic risk, so alpha_sharpe ~0.
    alpha_per = r.mean() - beta * b.mean()
    resid_vol_ann = float((r - alpha_per - beta * b).std() * np.sqrt(periods_per_year))
    alpha_sharpe = float(alpha_ann / resid_vol_ann) if resid_vol_ann > 1e-6 else 0.0
    correlation = float(r.corr(b)) if r.std() > 0 and b.std() > 0 else 0.0

    return Tearsheet(
        family=family,
        benchmark_name=benchmark_name,
        periods_per_year=periods_per_year,
        n_obs=n,
        n_trials=n_trials,
        cagr=float(m.cagr),
        ann_vol=ann_vol,
        max_drawdown=float(m.max_drawdown),
        var_95=var_95,
        cvar_95=cvar_95,
        sharpe=float(m.sharpe),
        sortino=float(m.sortino),
        calmar=float(m.calmar),
        beta=beta,
        alpha_ann=alpha_ann,
        information_ratio=information_ratio,
        alpha_sharpe=alpha_sharpe,
        correlation=correlation,
    )


def report_gate(report: Tearsheet) -> GateResult:
    """Pipeline gate: a strategy REPORTED as a Sharpe win but beta-dominated (its alpha-over-
    benchmark keeps <half the absolute Sharpe) is flagged WARN — the number is mostly
    market/systematic exposure, not alpha. Never itself a FAIL (a deliberate beta-tilt pod is
    legitimate); it forces the disclosure onto the record so no reviewer is fooled by an absolute
    Sharpe again. The mandatory benchmark in :func:`strategy_tearsheet` is the hard part; this is
    the readout."""
    if report.beta_dominated:
        return GateResult(
            "report_beta_dominated",
            Severity.WARN,
            f"absolute Sharpe {report.sharpe:+.2f} is mostly beta {report.beta:+.2f}; "
            f"alpha/IR only {report.alpha_sharpe:+.2f} vs {report.benchmark_name}",
            {"sharpe": report.sharpe, "alpha_sharpe": report.alpha_sharpe, "beta": report.beta},
        )
    return GateResult(
        "report_beta_dominated",
        Severity.OK,
        f"alpha Sharpe {report.alpha_sharpe:+.2f} (alpha survives the benchmark)",
        {"alpha_sharpe": report.alpha_sharpe, "beta": report.beta},
    )
