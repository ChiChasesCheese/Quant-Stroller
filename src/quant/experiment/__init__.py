"""Disciplined experiment toolkit — the project's anti-self-deception front door.

One import for the whole gated-research workflow:

    from quant.experiment import run_experiment, sweep, sweep_and_pbo, best, scoreboard

- ``run_experiment`` — the mandatory chokepoint: a signal -> the four gates (data quality,
  truncation/lookahead, deflated Sharpe, crowding) -> a ledgered verdict.
- ``sweep`` / ``sweep_and_pbo`` / ``best`` — a parameter grid with the multiple-testing
  haircut baked in (n_trials = grid size), optionally with the grid's Probability of Backtest
  Overfitting alongside.
- ``scoreboard`` / ``load_ledger`` — the honest cross-run record (every family tried, what
  gate blocked it, how few cleared everything).
- ``breakeven_sharpe`` / ``max_trials`` / ``minimum_gate_length`` / ``minimum_backtest_length`` — invert the Deflated
  Sharpe gate from each axis ("what Sharpe would it take / how much searching can this Sharpe
  afford / how many years of record does this Sharpe-after-N-trials need").
- ``probability_of_backtest_overfitting`` / ``cpcv_pbo`` — PBO for a whole sweep: CSCV
  block-halving, or the purged/embargoed CPCV split matrix with the C(N-1,k-1) reconstructed
  path Sharpes alongside.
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

from quant.experiment.alpha_league import (
    factor_corr_matrix,
    factor_weight_panels,
    feed_ensemble,
    feed_gate_book,
    load_strategy_returns,
    select_low_corr,
    signal_catalog,
    strategy_corr_matrix,
)
from quant.experiment.book import BookResult, book_diversification_gate, gate_book
from quant.experiment.capacity import (
    annual_turnover,
    capacity_usd,
    decay_gate,
    deployability_metrics,
    rolling_sharpe,
    sharpe_decay,
)
from quant.experiment.cpcv_learn import CPCVPrediction, cpcv_pbo_from_predictions, cpcv_predict
from quant.experiment.decay_monitor import (
    BookDecayInput,
    DecayReport,
    DecaySink,
    DefaultDecayMonitor,
    FanoutDecaySink,
    FilteringDecaySink,
    NotifyDecaySink,
    NullDecaySink,
    alert_decay_sink,
    decay_notification,
    file_decay_sink,
)
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import family_history, load_ledger, record, scoreboard
from quant.experiment.overfitting import cpcv_pbo, probability_of_backtest_overfitting
from quant.experiment.promotion import (
    BookCandidate,
    Candidate,
    GateOutcome,
    PromotionResult,
    confirmed,
    promote,
)
from quant.experiment.reconcile import ReconcileResult, reconcile
from quant.experiment.report_card import ReportCard, report_card_from_row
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
    minimum_gate_length,
    minimum_track_record_length,
    probabilistic_sharpe_ratio,
    sharpe_annualization_factor,
)
from quant.experiment.tracking import (
    MlflowTrackingSink,
    NullTrackingSink,
    TrackingSink,
    WandbTrackingSink,
    emit_tracking,
    tracking_sink,
)
from quant.experiment.walk_forward import (
    ReestimateMode,
    grid_size,
    reestimate_oos_returns,
    select_params,
)

__all__ = [
    "BookCandidate",
    "BookDecayInput",
    "BookResult",
    "CPCVPrediction",
    "Candidate",
    "CombinatorialSplit",
    "DecayReport",
    "DecaySink",
    "DefaultDecayMonitor",
    "FanoutDecaySink",
    "FilteringDecaySink",
    "GateOutcome",
    "HaircutResult",
    "HonestyReport",
    "MlflowTrackingSink",
    "NotifyDecaySink",
    "NullDecaySink",
    "NullTrackingSink",
    "PromotionResult",
    "ReconcileResult",
    "ReestimateMode",
    "ReportCard",
    "TrackingSink",
    "WandbTrackingSink",
    "alert_decay_sink",
    "annual_turnover",
    "best",
    "book_diversification_gate",
    "breakeven_sharpe",
    "capacity_usd",
    "combinatorial_purged_split",
    "confirmed",
    "cpcv_pbo",
    "cpcv_pbo_from_predictions",
    "cpcv_predict",
    "decay_gate",
    "decay_notification",
    "deployability_metrics",
    "emit_tracking",
    "expected_max_sharpe",
    "factor_corr_matrix",
    "factor_weight_panels",
    "family_history",
    "feed_ensemble",
    "feed_gate_book",
    "file_decay_sink",
    "gate_book",
    "grid_size",
    "haircut_sharpe",
    "honesty_report",
    "lo_annualized_sharpe",
    "load_ledger",
    "load_strategy_returns",
    "max_trials",
    "minimum_backtest_length",
    "minimum_gate_length",
    "minimum_track_record_length",
    "n_backtest_paths",
    "probabilistic_sharpe_ratio",
    "probability_of_backtest_overfitting",
    "promote",
    "purged_embargo_split",
    "reconcile",
    "reconstruct_cpcv_paths",
    "record",
    "reestimate_oos_returns",
    "report_card_from_row",
    "rolling_sharpe",
    "run_experiment",
    "scoreboard",
    "select_low_corr",
    "select_params",
    "sharpe_annualization_factor",
    "sharpe_decay",
    "signal_catalog",
    "strategy_corr_matrix",
    "sweep",
    "sweep_and_pbo",
    "tracking_sink",
]
