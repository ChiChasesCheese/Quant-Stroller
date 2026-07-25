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
from quant.experiment.book_e2e import book_e2e_check
from quant.experiment.capacity import deployability_metrics
from quant.experiment.harness import run_experiment
from quant.experiment.incubation import incubation_gate
from quant.experiment.stats import honesty_report
from quant.notify import NotificationManager, emit_notify, promotion_verdict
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
class BookCandidate(Candidate):
    """XS / multi-name book shape — execution gate uses :func:`book_e2e_check`.

    Research still runs on ``signal_fn`` + ``bundle``. Execution compares vectorized book
    CAGR vs :class:`~quant.backtest.book_engine.BookNautilusEngine` and records the CAGR
    gap on :attr:`PromotionResult.cagr_gap_bps` (qs-1yp.18)."""

    weights: pd.DataFrame = field(default_factory=pd.DataFrame)
    bars_by_code: dict[str, pd.DataFrame] = field(default_factory=dict)
    market: str = "us.stock"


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
    # incubation 第三闸(Davey):promote 决策后的 paper track 真实跑满天数 + 实现 Sharpe
    # 达标。confirmed(两闸)语义不变;deployable = confirmed AND incubation.passed ——
    # 没有孵化 track 的候选永远不可部署,回测确认只是入场券。
    incubation: GateOutcome | None = None
    deployable: bool = False
    # Whole-book execution gap (bps/yr); set only for :class:`BookCandidate` survivors.
    cagr_gap_bps: float | None = None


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
    require_honesty: bool = True,
    honesty_prob: float = 0.95,
    incubation_returns: dict[str, pd.Series] | None = None,
    incubation_min_days: int = 90,
    incubation_min_sharpe: float = 0.0,
    papertrack_root: Path | None = None,
    notify: NotificationManager | None = None,
    book_warn_gap_bps: float = 200.0,
) -> list[PromotionResult]:
    """Run each candidate through research → (if it survives) execution; confirm on both.

    ``n_trials`` is the multiple-testing count for the research gate's deflated Sharpe —
    pass the true number of configurations you tried, not 1, or DSR is too lenient.
    ``commission_bps`` pins the e2e fee (see `NautilusEngine`); ``execution_min_sharpe``
    is the e2e Sharpe a survivor must beat to be confirmed.

    ``BookCandidate`` survivors take the whole-book execution path
    (:func:`book_e2e_check` / ``BookNautilusEngine``); plain :class:`Candidate` keeps the
    single-symbol ``NautilusEngine`` path. ``book_warn_gap_bps`` is the abs CAGR-gap
    threshold for the book shape (default 200 bps/yr).

    ``require_honesty`` (on by default — G1.3 / qs-1yp.1) inserts the anti-self-deception
    battery (:func:`honesty_report`: Lo-corrected Sharpe / PSR / MinTRL / Harvey-Liu haircut)
    as a pre-gate between research and execution: a research survivor whose OOS return stream
    is not ``significant`` at ``honesty_prob`` is rejected *before* the expensive e2e gate
    runs (its :class:`~quant.experiment.stats.HonestyReport` is stored under
    ``research.detail["honesty"]`` for inspection). Pass ``require_honesty=False`` to opt
    out (legacy / byte-compatible escape hatch). This catches the failure mode a single
    Deflated-Sharpe pass on a short sample misses — an edge that can't clear its Minimum
    Track Record Length (our own residual-momentum study is exactly this case).

    ``notify`` (default ``None`` = CI quiet) fans research + promotion verdicts through an
    optional :class:`~quant.notify.NotificationManager` — distinct from decay/daily patrol.

    ``papertrack_root`` (qs-av1): when set, auto-loads post-decision returns for
    registered confirmed names via
    :func:`~quant.papertrack.incubation_feed.incubation_returns_for_confirmed`.
    Explicit ``incubation_returns`` entries win on name collision.
    """
    from quant.backtest.nautilus_engine import NautilusEngine

    fed: dict[str, pd.Series] = {}
    if papertrack_root is not None:
        from quant.papertrack.incubation_feed import incubation_returns_for_confirmed

        fed.update(incubation_returns_for_confirmed(out_root=papertrack_root))
    if incubation_returns is not None:
        fed.update(incubation_returns)
    incubation_returns = fed or None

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
            notify=notify,
        )
        research = GateOutcome(res.verdict == "PASS", res.sharpe, {"verdict": res.verdict})
        # Propagate the causal realized-beta gate (qs-d847) into the collapsed research
        # outcome, so the batch harness (quant.experiment.battery.measure_realized_beta) can
        # attach a sealed RealizedBetaReport to every cross-sectional L/S book WITHOUT
        # re-running a (non-causal) OLS. run_experiment always emits one "realized_beta" gate
        # — eligible=False + NaN for single-asset timing books — so this is set for every
        # candidate, before the research-reject / honesty-reject early exits below (a rejected
        # book still carries its beta for the scoreboard). Mirrors research.detail["honesty"].
        beta_gate = next((g for g in res.gates if g.name == "realized_beta"), None)
        if beta_gate is not None:
            research.detail["realized_beta_gate"] = beta_gate
        # F4: capital-allocator metrics (turnover / capacity / decay) on the candidate's book,
        # so promotion can rank on "capacity x net edge x no-decay", not raw Sharpe alone.
        dep = deployability_metrics(
            c.signal_fn(c.bundle), c.bundle, periods_per_year=periods_per_year
        )
        if not research.passed:
            outcome = PromotionResult(c.name, research, None, False, dep)
            results.append(outcome)
            emit_notify(
                notify,
                promotion_verdict(
                    name=c.name,
                    confirmed=False,
                    research_sharpe=res.sharpe,
                    execution_sharpe=None,
                    family=family,
                ),
            )
            continue

        # Honesty pre-gate: a research survivor must also clear the anti-self-deception
        # battery on its own OOS return stream before we pay for the (expensive) execution
        # gate. On by default (require_honesty=True); opt out with require_honesty=False.
        # An edge that passes Deflated Sharpe on a short sample but can't clear its Minimum
        # Track Record Length is stopped here, with the full report kept for inspection.
        if require_honesty:
            report = honesty_report(
                res.detail["oos_returns"],
                n_trials=n_trials,
                periods_per_year=periods_per_year,
                prob=honesty_prob,
            )
            research.detail["honesty"] = report
            if not report.significant:
                outcome = PromotionResult(c.name, research, None, False, dep)
                results.append(outcome)
                emit_notify(
                    notify,
                    promotion_verdict(
                        name=c.name,
                        confirmed=False,
                        research_sharpe=res.sharpe,
                        execution_sharpe=None,
                        family=family,
                    ),
                )
                continue

        cagr_gap_bps: float | None = None
        if isinstance(c, BookCandidate):
            book = book_e2e_check(
                c.weights,
                c.bars_by_code,
                market=c.market,
                fee_bps=commission_bps,
                warn_gap_bps=book_warn_gap_bps,
                periods_per_year=periods_per_year,
            )
            cagr_gap_bps = float(book.gap_bps)
            summary: dict[str, Any] = {
                **book.book.summary(),
                "vector_cagr": book.vector_cagr,
                "e2e_cagr": book.e2e_cagr,
                "gap_bps": book.gap_bps,
                "book_verdict": book.verdict,
            }
            e2e_sharpe = float(book.book.metrics.sharpe)
            passed = book.verdict == "ok" and e2e_sharpe >= execution_min_sharpe
            execution = GateOutcome(passed, e2e_sharpe, summary)
        else:
            e2e = NautilusEngine(commission_bps=commission_bps).run(
                c.bars, c.strategy, symbol=c.symbol, periods_per_year=periods_per_year
            )
            summary = dict(e2e.summary())
            e2e_sharpe = float(summary["sharpe"])
            execution = GateOutcome(e2e_sharpe >= execution_min_sharpe, e2e_sharpe, summary)
        is_confirmed = research.passed and execution.passed
        # incubation 第三闸:只有调用方提供了该候选决策后的 paper track 才可能 deployable。
        incubation: GateOutcome | None = None
        if incubation_returns is not None and c.name in incubation_returns:
            v = incubation_gate(
                incubation_returns[c.name],
                min_days=incubation_min_days,
                min_sharpe=incubation_min_sharpe,
                periods_per_year=periods_per_year,
            )
            incubation = GateOutcome(
                v.passed,
                v.sharpe,
                {
                    "days_elapsed": v.days_elapsed,
                    "required_days": v.required_days,
                    "reason": v.reason,
                },
            )
        outcome = PromotionResult(
            c.name,
            research,
            execution,
            is_confirmed,
            dep,
            incubation=incubation,
            deployable=is_confirmed and incubation is not None and incubation.passed,
            cagr_gap_bps=cagr_gap_bps,
        )
        results.append(outcome)
        emit_notify(
            notify,
            promotion_verdict(
                name=c.name,
                confirmed=is_confirmed,
                research_sharpe=res.sharpe,
                execution_sharpe=e2e_sharpe,
                family=family,
            ),
        )
    return results


def confirmed(results: list[PromotionResult]) -> list[PromotionResult]:
    """The candidates that cleared both gates — the only ones worth taking forward."""
    return [r for r in results if r.confirmed]
