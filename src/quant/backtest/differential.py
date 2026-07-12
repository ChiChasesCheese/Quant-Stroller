"""Differential (shadow) engine comparison — the honesty machine cross-checking itself.

Run one ``(signal, bars)`` fixture through several :class:`~quant.backtest.engine.SimEngine`
implementations and compare their metrics. Where two engines that *should* agree diverge,
that gap is the **finding** — e.g. our hand-rolled ``VectorEngine`` vs vectorbt's mass-
validated ``Portfolio``. This buys honest confidence in the ~80-line engine (or justifies
replacing it) without anyone having to eyeball equity curves.

Deliberately **engine-agnostic**: the harness only ever calls ``engine.run(signal, bars)``
(the ``SimEngine`` contract) and only ever reads ``.name/.signal/.bars/.dims`` off a fixture
(the ``FixtureLike`` contract). Adding a new engine (skfolio, …) or a new fixture is one entry
in a dict / list — the harness never changes. That is the low-coupling the ticket asks for.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

import pandas as pd

from quant.backtest.metrics import BacktestResult

# The six summary metrics a differential comparison keys on (all scale-invariant, so
# engines with different ``init_cash`` still compare cleanly).
DEFAULT_METRICS: tuple[str, ...] = (
    "total_return",
    "cagr",
    "sharpe",
    "sortino",
    "max_drawdown",
    "calmar",
)


class SimEngine(Protocol):
    """What the harness needs from an engine: ``run(signal, bars) -> BacktestResult``."""

    def run(
        self, signal: pd.Series, bars: pd.DataFrame, *, periods_per_year: int = 252
    ) -> BacktestResult: ...


class FixtureLike(Protocol):
    """What the harness needs from a fixture — duck-typed, so ``differential`` never
    imports ``fixtures`` (keeps the two modules decoupled)."""

    name: str
    signal: pd.Series
    bars: pd.DataFrame
    dims: tuple[str, ...]


@dataclass(frozen=True)
class MetricDiff:
    """One metric compared across engines on one fixture."""

    metric: str
    values: dict[str, float]  # engine name -> metric value
    max_abs_gap: float  # max - min across engines (NaNs ignored)
    within_tol: bool


@dataclass(frozen=True)
class FixtureDiff:
    """All metric comparisons for one fixture."""

    fixture: str
    dims: tuple[str, ...]
    metric_diffs: list[MetricDiff]

    @property
    def agree(self) -> bool:
        """True iff every compared metric is within tolerance across all engines."""
        return all(m.within_tol for m in self.metric_diffs)

    def worst(self) -> MetricDiff | None:
        """The metric with the largest cross-engine gap (attribution: *where* they differ)."""
        return max(self.metric_diffs, key=lambda m: m.max_abs_gap, default=None)


@dataclass(frozen=True)
class DiffReport:
    """The full differential result over all fixtures and engines."""

    engines: list[str]
    fixtures: list[FixtureDiff]

    @property
    def n_total(self) -> int:
        return len(self.fixtures)

    @property
    def n_agree(self) -> int:
        return sum(1 for f in self.fixtures if f.agree)

    def divergences(self) -> list[FixtureDiff]:
        """Fixtures where at least one metric exceeds tolerance — the findings."""
        return [f for f in self.fixtures if not f.agree]

    def to_dict(self) -> dict[str, object]:
        """JSON-friendly receipt (freeze into ``research/`` like book_e2e_framework_compare)."""
        return {
            "engines": list(self.engines),
            "n_agree": self.n_agree,
            "n_total": self.n_total,
            "fixtures": [
                {
                    "fixture": f.fixture,
                    "dims": list(f.dims),
                    "agree": f.agree,
                    "metrics": {
                        m.metric: {
                            "values": m.values,
                            "max_abs_gap": m.max_abs_gap,
                            "within_tol": m.within_tol,
                        }
                        for m in f.metric_diffs
                    },
                }
                for f in self.fixtures
            ],
        }


def differential_compare(
    engines: Mapping[str, SimEngine],
    fixtures: Iterable[FixtureLike],
    *,
    tol: float = 1e-9,
    metrics: tuple[str, ...] = DEFAULT_METRICS,
) -> DiffReport:
    """Run every fixture through every engine and compare their metrics.

    For each fixture and each metric, the cross-engine gap is ``max - min`` over the
    engines' summary values (NaNs ignored); a fixture "agrees" when every metric's gap
    is ``<= tol``. Divergences carry attribution (which metric, how big, which engines).
    The harness is oblivious to *which* engines these are — it only calls ``.run``.
    """
    names = list(engines.keys())
    fixture_diffs: list[FixtureDiff] = []
    for fx in fixtures:
        summaries: dict[str, dict[str, float]] = {}
        for name, engine in engines.items():
            summaries[name] = engine.run(fx.signal, fx.bars).summary()
        metric_diffs: list[MetricDiff] = []
        for metric in metrics:
            values = {name: float(summaries[name].get(metric, math.nan)) for name in names}
            finite = [v for v in values.values() if not math.isnan(v)]
            gap = (max(finite) - min(finite)) if len(finite) >= 2 else 0.0
            metric_diffs.append(
                MetricDiff(
                    metric=metric,
                    values=values,
                    max_abs_gap=gap,
                    within_tol=gap <= tol,
                )
            )
        fixture_diffs.append(
            FixtureDiff(fixture=fx.name, dims=tuple(fx.dims), metric_diffs=metric_diffs)
        )
    return DiffReport(engines=names, fixtures=fixture_diffs)
