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
- **financing (MANDATORY, qs-mrf2)**: ``net_exposure``, ``financing_rate`` — see below

The second trap, same shape as the first: a Sharpe computed with ``risk_free=0.0`` on a book that
is NOT self-financing. :func:`quant.backtest.metrics.compute_metrics` says so in its own docstring
("Default 0.0 is correct for a self-financing market-neutral long/short book"), but nothing checked
it. The C7 FP-BAB "weak lead" (``research/scout_gate_qs5cu_results.json``) reported +4.88%/yr while
running ``avg_net_exposure = +0.635``: it kept 63.5% of the book net long and charged zero for the
capital that ties up. The control was in the same file — the SAME signal dollar+beta-neutralised
(``cap_0.0``, net -0.006) earned -0.06%/yr, i.e. the headline WAS the tilt. So ``net_exposure`` and
``financing_rate`` are required fields: a report either states what the book was net long and what
it paid for it, or it is not a report. ``net_exposure`` defaults to NaN — *undisclosed*, which is
itself flagged; there is no way to claim self-financing by saying nothing.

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

#: |net exposure| at or below this is a self-financing book — it ties up no net capital, so a
#: zero financing rate IS the right rate for its excess-return ratios. The qs-5cu dollar+beta
#: neutral control sat at -0.0055; the FP-BAB variant it corrected sat at +0.6348.
NET_EXPOSURE_TOL = 0.05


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
    # financing (mandatory — what the book was net long, and what it paid for it)
    net_exposure: float  # mean signed sum of weights; NaN = NOT disclosed (itself a flag)
    financing_rate: float  # ANNUAL rate charged against that net exposure in the ratios below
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

    @property
    def financing_undisclosed(self) -> bool:
        """True when the risk-adjusted ratios were computed as if the book were self-financing
        and it demonstrably was not — or when nobody said what it was.

        Two ways to earn the flag: (1) ``net_exposure`` is NaN, i.e. the book never disclosed how
        much capital it tied up, so the ``financing_rate`` cannot be checked against anything;
        (2) it ran materially net long or net short (``|net| > NET_EXPOSURE_TOL``) with
        ``financing_rate == 0``, i.e. the Sharpe pocketed the risk-free rate on borrowed money.
        This is the flag that catches the +4.88%/yr-is-63.5%-net-long trap (qs-mrf2)."""
        if not np.isfinite(self.net_exposure):
            return True
        return abs(self.net_exposure) > NET_EXPOSURE_TOL and self.financing_rate == 0.0

    @property
    def financing_drag_ann(self) -> float:
        """Annual financing cost actually booked into the ratios: ``net_exposure * rate``. NaN
        when the exposure was never disclosed."""
        return float(self.net_exposure * self.financing_rate)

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
            "net_exposure": round(self.net_exposure, 4),
            "financing_rate": round(self.financing_rate, 4),
            "financing_undisclosed": self.financing_undisclosed,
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
    net_exposure: float = float("nan"),
    financing_rate: float | None = None,
) -> Tearsheet:
    """Compute THE standardized report. ``benchmark`` is REQUIRED — there is no path to a report
    without the alpha/beta separation, by design. ``returns`` and ``benchmark`` are per-period
    return series; they are inner-joined on their common dates before any statistic is computed.

    ``n_trials`` (the honest Deflated-Sharpe multiple-testing count) travels with the report so a
    Sharpe is never quoted without the campaign size that earned it.

    ``net_exposure`` is the book's mean signed exposure (``weights.sum(axis=1).mean()`` —
    :func:`quant.portfolio.allocation.net_exposure`) and ``risk_free`` the ANNUAL rate charged
    against it in the Sharpe/Sortino. Leaving ``net_exposure`` out records NaN = *undisclosed*,
    which :attr:`Tearsheet.financing_undisclosed` flags: silence is not a self-financing claim
    (qs-mrf2)."""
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
        net_exposure=float(net_exposure),
        # qs-be5w split these two apart. ``risk_free`` drives the RATIO ARITHMETIC
        # (``compute_metrics`` subtracts it); ``financing_rate`` is the DISCLOSURE — the rate the
        # book was actually charged. They coincide only when the caller hands over raw returns and
        # asks the tearsheet to do the subtraction. Since qs-be5w the harness charges financing
        # into the return series itself, so it passes ``risk_free=0`` (no second deduction) and
        # ``financing_rate=<what it charged>`` — otherwise the book would pay twice and
        # ``financing_gate`` would still WARN about a cost that had already been paid.
        financing_rate=float(risk_free if financing_rate is None else financing_rate),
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


def financing_gate(report: Tearsheet) -> GateResult:
    """Pipeline gate: the risk-adjusted ratios assumed a self-financing book that wasn't (qs-mrf2).

    WARN — like ``report_beta_dominated``, never a FAIL: a deliberate net-long book is legitimate
    (a long-only pod runs net +1.0 by construction), and a WARN can never flip a PASS/REJECT
    verdict. What it does is put the two numbers a reader needs on the record, in the message,
    every time: how much capital the book actually tied up, and what it was charged for it. The
    C7 FP-BAB weak lead had both available in its own results file and neither in its headline."""
    detail: dict[str, float | bool] = {
        "net_exposure": report.net_exposure,
        "financing_rate": report.financing_rate,
        "financing_drag_ann": report.financing_drag_ann,
        "tolerance": NET_EXPOSURE_TOL,
    }
    if not np.isfinite(report.net_exposure):
        return GateResult(
            "financing_disclosure",
            Severity.WARN,
            f"net exposure NOT disclosed — Sharpe {report.sharpe:+.2f} was computed at a "
            f"{report.financing_rate:.2%}/yr financing rate against an unknown book; "
            "pass net_exposure=weights.sum(axis=1).mean()",
            detail,
        )
    if report.financing_undisclosed:
        return GateResult(
            "financing_disclosure",
            Severity.WARN,
            f"book runs {report.net_exposure:+.2f} net exposure but its ratios charge "
            f"0.00%/yr financing — Sharpe {report.sharpe:+.2f} is NOT an excess Sharpe; at a "
            f"4%/yr funding rate that is ~{abs(report.net_exposure) * 0.04:.2%}/yr unbooked "
            "(compute_metrics: risk_free=0 holds only for a self-financing book)",
            detail,
        )
    if abs(report.net_exposure) <= NET_EXPOSURE_TOL:
        return GateResult(
            "financing_disclosure",
            Severity.OK,
            f"self-financing: net exposure {report.net_exposure:+.3f} within "
            f"{NET_EXPOSURE_TOL:g}, so a {report.financing_rate:.2%}/yr rate is the right rate",
            detail,
        )
    return GateResult(
        "financing_disclosure",
        Severity.OK,
        f"net exposure {report.net_exposure:+.2f} financed at {report.financing_rate:.2%}/yr "
        f"({report.financing_drag_ann:.2%}/yr charged into the ratios)",
        detail,
    )
