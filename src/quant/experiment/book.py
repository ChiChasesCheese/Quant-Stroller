"""Gate a multi-pod book — the statistical kill applied to the combined book.

``run_experiment`` gates a single signal; ``promote`` runs a candidate through the
research AND execution gates. This module applies the same honesty bar one level up,
to a *book* of pods: the blended firm return must clear a **deflated-Sharpe** gate
(is the combined edge real after the multiple testing that produced it) AND the
diversification must be *real* (combining the sleeves actually beats the best single
one, rather than being a pile of redundant streams). It composes the central
allocator (``quant.portfolio.allocation.allocate``) with the experiment gates — so a
book is held to the same standard as any idea, and a flattering blend can't slip
through just because its parts looked good apart.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.quality import Severity
from quant.experiment.gates import GateResult, deflated_sharpe_gate
from quant.experiment.ledger import family_history
from quant.experiment.ledger import record as ledger_record
from quant.portfolio.allocation import (
    _DEFAULT_LIMITS,
    AllocationResult,
    PodRiskLimits,
    allocate,
)
from quant.portfolio.attribution import (
    candidate_marginal_contributions,
    marginal_contribution_report,
    marginal_contribution_summary,
)
from quant.portfolio.risk_metrics import expected_shortfall, value_at_risk
from quant.portfolio.sleeves import diversification_report


@dataclass
class BookResult:
    """The book's verdict plus its allocation audit trail.

    ``allocation`` is the full :class:`AllocationResult` (per-pod weights + stop-outs),
    so a PASS/REJECT always comes with *why* — the capital actually held each day.
    """

    verdict: str
    sharpe: float
    allocation: AllocationResult
    gates: list[GateResult] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


def _as_dict(pod_returns: dict[str, pd.Series] | pd.DataFrame) -> dict[str, pd.Series]:
    if isinstance(pod_returns, pd.DataFrame):
        return {str(c): pod_returns[c] for c in pod_returns.columns}
    return dict(pod_returns)


def book_diversification_gate(
    pod_returns: dict[str, pd.Series] | pd.DataFrame, *, periods_per_year: int = 252
) -> GateResult:
    """WARN when combining the sleeves buys no diversification.

    Uses the diversification ratio (combined Sharpe / the best single sleeve's Sharpe):
    a ratio <= 1 means the blend does not beat just holding the best sleeve, so the
    'many low-correlation pods' premise is illusory for this set. Informational (WARN,
    not FAIL) — a redundant book is weak, not invalid."""
    rep = diversification_report(_as_dict(pod_returns), periods_per_year=periods_per_year)
    ratio = float(rep["div_ratio"])  # type: ignore[arg-type]
    detail = {"div_ratio": ratio, "mean_correlation": rep["mean_correlation"]}
    if ratio <= 1.0:
        return GateResult(
            "diversification",
            Severity.WARN,
            f"combined Sharpe does not beat the best single sleeve "
            f"(div_ratio={ratio:.2f}) — diversification illusory",
            detail,
        )
    return GateResult(
        "diversification", Severity.OK, f"diversification real (div_ratio={ratio:.2f})", detail
    )


def gate_book(
    pod_returns: dict[str, pd.Series] | pd.DataFrame,
    *,
    n_trials: int,
    window: int,
    limits: PodRiskLimits = _DEFAULT_LIMITS,
    max_gross: float = 1.0,
    periods_per_year: int = 252,
    decorrelate: bool = False,
    max_weight: float | None = None,
    capacity_usd: Mapping[str, float] | None = None,
    firm_nav: float | None = None,
    family: str = "book",
    ledger_root: Path | None = None,
    exp_id: str | None = None,
    candidates: dict[str, pd.Series] | None = None,
    test_weights: tuple[float, ...] = (0.05, 0.10, 0.20),
) -> BookResult:
    """Allocate a set of pods into a book and gate the combined firm return.

    Pipeline: ``allocate`` (two-tier risk + dynamic capital + optional F4 capacity
    upper-bound scale) -> deflated-Sharpe gate on the book's firm return (``n_trials`` =
    how many book configurations you tried — pass the true count or the DSR is too
    lenient) + a real-diversification check. A FAIL on any blocking gate => ``REJECT``.
    Capacity is forwarded to ``allocate`` as a weight scaler only — it never becomes a
    book-level kill gate. Returns the verdict alongside the full allocation audit trail.

    Optional ``candidates`` attaches a **report-only** delta-Sharpe decomposition
    (return-driven vs diversification-driven + fixed ``test_weights`` sweep) against the
    allocated firm return — never a kill gate (qs-r0c).

    When ``ledger_root`` is given, the book's verdict / Sharpe / gate severities are recorded
    to the honest research ledger under ``family`` (schema-tolerant, so book rows sit beside
    single-signal ``run_experiment`` rows and show up in the scoreboard)."""
    alloc = allocate(
        pod_returns,
        window=window,
        limits=limits,
        max_gross=max_gross,
        periods_per_year=periods_per_year,
        decorrelate=decorrelate,
        max_weight=max_weight,
        capacity_usd=capacity_usd,
        firm_nav=firm_nav,
    )
    firm = alloc.firm_return.dropna()
    metrics = compute_metrics((1.0 + firm).cumprod(), periods_per_year=periods_per_year)
    row_id = exp_id or f"book_{uuid.uuid4().hex[:12]}"
    # qs-pj1g: pay the SAME cumulative multiple-testing charge `run_experiment` pays, BEFORE
    # building the gate. This used to write a verdict row with only a local `n_trials`, so
    # `_cumulative_trials` scored it 0 while `_realized_dispersion` still consumed its Sharpe —
    # a row that moved the family's DSR benchmark without paying for the search that produced
    # it. ADR-0004 says verdicts come from one place; until they do, the second producer at
    # least has to settle the same bill.
    effective_trials = int(n_trials)
    realized_sr_std: float | None = None
    if ledger_root is not None:
        prior_trials, realized_sr_std = family_history(ledger_root, family, exclude_exp_id=row_id)
        effective_trials = int(n_trials) + prior_trials
    gates = [
        deflated_sharpe_gate(
            firm,
            effective_trials,
            periods_per_year=periods_per_year,
            trials_sr_std=realized_sr_std,
        ),
        book_diversification_gate(pod_returns, periods_per_year=periods_per_year),
    ]
    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"
    if ledger_root is not None:
        ledger_record(
            {
                "exp_id": row_id,
                "family": family,
                "verdict": verdict,
                "sharpe": float(metrics.sharpe),
                # local count on purpose — `_cumulative_trials` SUMS this column across runs,
                # so the stored value must be this run's own budget, same convention as
                # `run_experiment`. The effective figure is derived, never re-summed.
                "n_trials": int(n_trials),
                "n_trials_effective": effective_trials,
                "n_trials_effective_scope": "family-union",
                **{f"gate_{g.name}": g.severity.value for g in gates},
            },
            root=ledger_root,
        )
    detail: dict[str, Any] = {
        "div_ratio": gates[1].detail["div_ratio"],
        "metrics": metrics.summary(),
        # tail risk a central risk desk always reads alongside the verdict (book-level VaR)
        "var_95": value_at_risk(firm, level=0.05),
        "es_95": expected_shortfall(firm, level=0.05),
    }
    if candidates:
        mcs = candidate_marginal_contributions(
            firm,
            candidates,
            test_weights=test_weights,
            periods_per_year=periods_per_year,
        )
        detail["marginal_contributions"] = [marginal_contribution_summary(mc) for mc in mcs]
        detail["marginal_contribution_report"] = "\n".join(
            marginal_contribution_report(mc) for mc in mcs
        )
    return BookResult(
        verdict=verdict,
        sharpe=float(metrics.sharpe),
        allocation=alloc,
        gates=gates,
        detail=detail,
    )
