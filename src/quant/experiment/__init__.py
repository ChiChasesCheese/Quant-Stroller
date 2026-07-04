"""Disciplined experiment toolkit — the project's anti-self-deception front door.

One import for the whole gated-research workflow:

    from quant.experiment import run_experiment, sweep, sweep_and_pbo, best, scoreboard

- ``run_experiment`` — the mandatory chokepoint: a signal -> the four gates (data quality,
  truncation/lookahead, deflated Sharpe, crowding) -> a ledgered verdict. The DSR gate's N
  accumulates across rounds: the passed ``n_trials`` plus the family's cumulative prior
  trials from the ledger (``cumulative_trials``), with the family's measured Sharpe
  dispersion (``family_sharpe_std``) replacing the null approximation once history is deep
  enough — history is never forgotten, the bar only rises.
- ``sweep`` / ``sweep_and_pbo`` / ``best`` — a parameter grid with the multiple-testing
  haircut baked in (n_trials = grid size + the family's ledger history), optionally with the
  grid's Probability of Backtest Overfitting alongside.
- ``scoreboard`` / ``load_ledger`` — the honest cross-run record (every family tried, what
  gate blocked it, how few cleared everything, 累计 N + 当前 DSR per family).
- ``breakeven_sharpe`` / ``max_trials`` / ``minimum_backtest_length`` — invert the Deflated
  Sharpe gate from each axis ("what Sharpe would it take / how much searching can this Sharpe
  afford / how many years of record does this Sharpe-after-N-trials need").
- ``probability_of_backtest_overfitting`` — CSCV/PBO for a whole sweep.
- ``probabilistic_sharpe_ratio`` / ``expected_max_sharpe`` — the underlying DSR statistics.
- ``promote`` / ``Candidate`` / ``confirmed`` — the dual-gate funnel: research survivors
  (this toolkit) are re-tested through the NautilusEngine execution gate; ``true AND true``.
- ``annual_turnover`` / ``capacity_usd`` / ``sharpe_decay`` / ``decay_gate`` /
  ``deployability_metrics`` — the capital-allocator axis (turnover / capacity / OOS decay)
  attached to every ``PromotionResult``.

These implement the Bailey/Borwein/López de Prado/Zhu and Harvey-Liu multiple-testing line;
see ``docs/concepts/multiple-testing.md``.
"""

from __future__ import annotations

from quant.experiment.book import BookResult, book_diversification_gate, gate_book
from quant.experiment.capacity import (
    annual_turnover,
    capacity_usd,
    decay_gate,
    deployability_metrics,
    rolling_sharpe,
    sharpe_decay,
)
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import (
    cumulative_trials,
    family_sharpe_std,
    load_ledger,
    record,
    scoreboard,
)
from quant.experiment.overfitting import probability_of_backtest_overfitting
from quant.experiment.promotion import (
    Candidate,
    GateOutcome,
    PromotionResult,
    confirmed,
    promote,
)
from quant.experiment.reconcile import ReconcileResult, reconcile
from quant.experiment.search import best, sweep, sweep_and_pbo
from quant.experiment.splits import (
    CombinatorialSplit,
    combinatorial_purged_split,
    n_backtest_paths,
    purged_embargo_split,
    reconstruct_cpcv_paths,
)
from quant.experiment.stats import (
    HaircutResult,
    HonestyReport,
    breakeven_sharpe,
    expected_max_sharpe,
    haircut_sharpe,
    honesty_report,
    lo_annualized_sharpe,
    max_trials,
    minimum_backtest_length,
    minimum_track_record_length,
    probabilistic_sharpe_ratio,
    sharpe_annualization_factor,
)

__all__ = [
    "BookResult",
    "Candidate",
    "CombinatorialSplit",
    "GateOutcome",
    "HaircutResult",
    "HonestyReport",
    "PromotionResult",
    "ReconcileResult",
    "annual_turnover",
    "best",
    "book_diversification_gate",
    "breakeven_sharpe",
    "capacity_usd",
    "combinatorial_purged_split",
    "confirmed",
    "cumulative_trials",
    "decay_gate",
    "deployability_metrics",
    "expected_max_sharpe",
    "family_sharpe_std",
    "gate_book",
    "haircut_sharpe",
    "honesty_report",
    "lo_annualized_sharpe",
    "load_ledger",
    "max_trials",
    "minimum_backtest_length",
    "minimum_track_record_length",
    "n_backtest_paths",
    "probabilistic_sharpe_ratio",
    "probability_of_backtest_overfitting",
    "promote",
    "purged_embargo_split",
    "reconcile",
    "reconstruct_cpcv_paths",
    "record",
    "rolling_sharpe",
    "run_experiment",
    "scoreboard",
    "sharpe_annualization_factor",
    "sharpe_decay",
    "sweep",
    "sweep_and_pbo",
]
