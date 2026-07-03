"""Dual-gate promotion — the ``true AND true`` funnel made executable.

A candidate is *confirmed* only if it clears BOTH gates:

1. the **vectorized research gate** (`run_experiment`: purged-CV / DSR / data-quality /
   truncation-invariance) — cheap, answers *is the edge statistically real*; and
2. the **NautilusEngine execution gate** (real fills / slippage / commission) — answers
   *does it survive realistic execution*.

The research gate runs first; only its survivors pay for the (much more expensive) e2e
gate. This is the one place the project's two-engine philosophy is encoded as code rather
than prose. A `Candidate` carries both representations of the same idea — a ``signal_fn``
(weight panel) for the research gate and a `Strategy` (+ bars + symbol) for the e2e gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from quant.backtest.engine import SignalFn
from quant.experiment.capacity import deployability_metrics
from quant.experiment.harness import run_experiment
from quant.strategy.base import Strategy


@dataclass
class Candidate:
    """One idea in both forms the two gates need.

    ``signal_fn`` + ``bundle`` feed the vectorized research gate; ``strategy`` + ``bars``
    + ``symbol`` feed the NautilusEngine e2e gate. They must express the *same* logic on
    the *same* asset, or the two gates aren't testing the same thing."""

    name: str
    signal_fn: SignalFn
    strategy: Strategy
    bundle: dict[str, pd.DataFrame]
    bars: pd.DataFrame
    symbol: str


@dataclass
class GateOutcome:
    passed: bool
    sharpe: float
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class PromotionResult:
    name: str
    research: GateOutcome
    execution: GateOutcome | None  # None when the research gate rejected (e2e skipped)
    confirmed: bool
    deployability: dict[str, Any] = field(default_factory=dict)  # F4: turnover / capacity / decay


def promote(
    candidates: list[Candidate],
    *,
    ledger_root: Path,
    n_trials: int,
    lookback: int = 20,
    holding: int = 5,
    research_fee_bps: float = 5.0,
    periods_per_year: int = 252,
    commission_bps: float | None = None,
    execution_min_sharpe: float = 0.0,
    family: str = "promotion",
) -> list[PromotionResult]:
    """Run each candidate through research → (if it survives) execution; confirm on both.

    ``n_trials`` is the multiple-testing count for the research gate's deflated Sharpe —
    pass the true number of configurations you tried, not 1, or DSR is too lenient.
    ``commission_bps`` pins the e2e fee (see `NautilusEngine`); ``execution_min_sharpe``
    is the e2e Sharpe a survivor must beat to be confirmed."""
    from quant.backtest.nautilus_engine import NautilusEngine

    results: list[PromotionResult] = []
    for c in candidates:
        res = run_experiment(
            c.signal_fn,
            c.bundle,
            family=family,
            lookback=lookback,
            holding=holding,
            n_trials=n_trials,
            ledger_root=ledger_root,
            fee_bps=research_fee_bps,
            periods_per_year=periods_per_year,
            exp_id=f"{family}_{c.name}_research",
        )
        research = GateOutcome(res.verdict == "PASS", res.sharpe, {"verdict": res.verdict})
        # F4: capital-allocator metrics (turnover / capacity / decay) on the candidate's book,
        # so promotion can rank on "capacity x net edge x no-decay", not raw Sharpe alone.
        dep = deployability_metrics(
            c.signal_fn(c.bundle), c.bundle, periods_per_year=periods_per_year
        )
        if not research.passed:
            results.append(PromotionResult(c.name, research, None, False, dep))
            continue

        e2e = NautilusEngine(commission_bps=commission_bps).run(
            c.bars, c.strategy, symbol=c.symbol, periods_per_year=periods_per_year
        )
        summary = e2e.summary()
        e2e_sharpe = float(summary["sharpe"])
        execution = GateOutcome(e2e_sharpe >= execution_min_sharpe, e2e_sharpe, summary)
        results.append(
            PromotionResult(c.name, research, execution, research.passed and execution.passed, dep)
        )
    return results


def confirmed(results: list[PromotionResult]) -> list[PromotionResult]:
    """The candidates that cleared both gates — the only ones worth taking forward."""
    return [r for r in results if r.confirmed]
