"""run_experiment — the mandatory chokepoint every backtest goes through.

qs-u201: internally, ``run_experiment`` is exactly two stages composed —
:func:`precompute_experiment` (OOS returns + every gate that never reads the ledger,
embarrassingly parallel, ~99% of the CPU) followed by :func:`finish_experiment`
(family_history charge, DSR/net-gain gate, ledger write — serial and cheap, a strict
write-order dependency). ``run_experiment``'s own signature and single-call behavior are
UNCHANGED (dozens of existing call sites); the split exists so a batch runner
(``quant.experiment.alpha_queue.run_queue``) can run stage A in a worker pool and stage B
serially, in queue order, in the main process — the real fix for the same-family
under-charge the old ``SameFamilyParallelError`` guardrail used to refuse outright.
"""

from __future__ import annotations

import math
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import pandas as pd

from quant.backtest.engine import BacktestEngine, SignalFn, VectorEngine
from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.backtest.trades import trade_stats, trades_from_weights
from quant.config import PROJECT_ROOT, market_config
from quant.core.clock import daily_periods_per_year
from quant.core.cost_model import resolve_fee_bps
from quant.core.financing import CarryConvention, FinancingCharge, financing_charge
from quant.core.market_structure import (
    ConstructFn,
    MarketStructure,
    TradeMode,
    compose_constructs,
)
from quant.data.macro.rates import short_rate_series
from quant.data.quality import Severity
from quant.experiment import ledger
from quant.experiment.capacity import decay_gate, sharpe_decay
from quant.experiment.gates import (
    GateResult,
    crowding_warn,
    data_quality_gate,
    deflated_sharpe_gate,
    overlay_net_gain_gate,
    realized_beta_gate,
    scoring_coverage_gate,
    tail_gain_gate,
    trade_mode_gate,
    truncation_invariance_gate,
)
from quant.experiment.splits import purged_embargo_split
from quant.experiment.tearsheet import financing_gate, report_gate, strategy_tearsheet
from quant.experiment.tracking import emit_tracking
from quant.experiment.walk_forward import (
    ReestimateMode,
    grid_combinations,
    reestimate_oos_returns,
)
from quant.notify import NotificationManager, emit_notify, experiment_verdict
from quant.portfolio.allocation import net_exposure

ReestimateArg = Literal["none", "once", "rolling"]

if TYPE_CHECKING:
    from quant.backtest.costs import CostModel

# A stateless default engine instance, shared across calls (the vectorized
# purged/embargo simulation that used to live inline as ``_oos_returns``).
_DEFAULT_ENGINE: BacktestEngine = VectorEngine()

# ``ConstructFn`` (the post-signal portfolio-shaping hook: vol-target / turnover-reduction,
# taking the raw weights AND the bundle so it can read prices for risk scaling) is defined once
# in ``quant.core.market_structure`` — the same module that produces one via ``as_construct`` —
# and imported here, so the seam contract has a single home.

#: What a caller may hand ``construct=``: one hook, or a stack of them applied left-to-right.
#: The Sequence form exists because ``construct`` is NOT the market's slot — the harness always
#: appends the named market's own enforcement after the caller's (qs-e1nu.2) — so a caller who
#: wants two shaping steps should not have to hand-compose them (and get the order wrong).
ConstructArg = ConstructFn | Sequence[ConstructFn] | None


def _resolve_source_script() -> str | None:
    """Best-effort path of the top-level script that called :func:`run_experiment`, relative to
    the repo root (qs-6yyk.25).

    The clutter audit (R5/R6) found that NOTHING in the ledger row ties a verdict back to the
    script that produced it — 33 research scripts survived only because their ``exp_id``/
    ``family`` string literals happened to still be grep-able in ``research/**/*.py``. That is
    a fragile, manual reconstruction; this makes the link automatic and queryable.

    Prefers ``__main__.__file__`` (set for both ``python foo.py`` and ``python -m pkg.mod``);
    falls back to ``sys.argv[0]``. **Under pytest this is never the individual test file** —
    Python does not expose the running test module as ``__main__``; the value pytest's own
    entry point resolves to. Measured (qs-6yyk.25, pinned in
    ``tests/experiment/test_ledger_source_script.py``): whether that lands as a repo-relative
    path or ``None`` depends on where the interpreter's ``bin/pytest`` console script lives —
    inside the checkout's own ``.venv`` (the common case: ``uv run pytest``) it resolves to
    something like ``.venv/bin/pytest``; from a global/outside-repo interpreter it resolves to
    ``None`` (outside :data:`quant.config.PROJECT_ROOT`). Neither is a research script, but
    that is honest — a stack-walking guess at "the test file that called this" would attribute
    rows to whichever caller ran first, which is not meaningfully more honest.
    """
    import __main__

    candidate: str | None = getattr(__main__, "__file__", None)
    if not candidate and sys.argv and sys.argv[0]:
        candidate = sys.argv[0]
    if not candidate:
        return None
    try:
        return str(Path(candidate).resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return None  # outside the repo (installed console script, frozen build, ...)


def _normalize_construct(construct: ConstructArg) -> ConstructFn | None:
    """Fold the caller's ``construct=`` into a single hook, or ``None`` when there is none.

    ``None``/empty stays ``None`` rather than collapsing to the identity: the no-construct path
    then still calls the raw signal directly, which is what keeps it byte-for-byte what it was
    before the hook existed."""
    if construct is None:
        return None
    if callable(construct):
        return construct
    fns = tuple(construct)
    return compose_constructs(*fns) if fns else None


#: ``run_experiment`` kwargs that belong to stage B (:func:`finish_experiment`) — the ledger
#: interaction, never part of stage A. ``quant.experiment.alpha_queue`` reads this to split its
#: own ``**experiment_kwargs`` between the two stages when it runs ``precompute_experiment`` in
#: a worker pool (qs-u201); listed here so the two modules cannot silently drift apart.
STAGE_B_KWARGS: frozenset[str] = frozenset({"use_ledger_trials", "notify"})


def _risk_report_detail(
    market: str | None,
    bundle: dict[str, pd.DataFrame],
    oos_weights: pd.DataFrame,
    periods_per_year: int,
) -> dict[str, Any]:
    """F1 fit + F3 attribution on the realized OOS book — the ``risk_report=True`` payload.

    Builds the named market's configured exposures (:func:`quant.risk.market.market_exposures`),
    fits the cross-sectional :class:`~quant.risk.FactorModel` on the bundle's close returns,
    attributes the strategy's realized OOS PnL into factor vs specific, and prices the
    final-date book's ex-ante vol (annualized by ``periods_per_year``). Returns
    ``{"skipped": <reason>}`` instead of fitting when it can't do so honestly (no ``market``,
    cross-section narrower than the market's ``min_names``), and catches everything else —
    the risk report is a passenger, it must never crash the experiment.
    """
    if market is None:
        return {"skipped": "risk_report needs market= (per-market exposure windows)"}
    close = bundle.get("close")
    if close is None or close.empty:
        return {"skipped": "bundle has no close panel"}
    try:
        # lazy imports: keep harness standalone-importable (the oos_returns lesson) and the
        # risk layer a strictly optional passenger.
        from quant.risk import FactorModel, attribute_pnl
        from quant.risk.market import DEFAULT_MIN_NAMES, market_exposures, risk_config

        min_names = int(risk_config(market).get("min_names", DEFAULT_MIN_NAMES))
        n_names = int(close.notna().any().sum())
        if n_names < min_names:
            return {"skipped": f"cross-section too narrow: {n_names} names < min_names={min_names}"}
        if oos_weights.empty:
            return {"skipped": "no realized OOS weights"}

        exposures = market_exposures(market, close, volume=bundle.get("volume"))
        returns = close.pct_change(fill_method=None)
        model = FactorModel.fit(returns, exposures)
        # The engine's oos_weights are already the HELD book (signal shifted one bar);
        # attribute_pnl shifts internally (weight formed on t-1 earns the return on t), so
        # un-shift once — its held book then equals the engine's realized book exactly.
        rets_oos = returns.reindex(index=oos_weights.index, columns=oos_weights.columns)
        attr = attribute_pnl(oos_weights.shift(-1), rets_oos, model)
        summary = attr.summary()
        by_factor = summary["by_factor"]
        assert isinstance(by_factor, pd.Series)
        top = str(by_factor.abs().idxmax())
        total = float(summary["total"])  # type: ignore[arg-type]
        exante = model.risk(oos_weights.iloc[-1].fillna(0.0)) * float(periods_per_year) ** 0.5
        return {
            "factor_share": float(summary["factor_share"]),  # type: ignore[arg-type]
            "specific_share": float(summary["specific"]) / total if total else float("nan"),  # type: ignore[arg-type]
            "top_factor": top,
            "top_factor_share": float(by_factor[top]) / total if total else float("nan"),
            "exante_vol": float(exante),
            "n_names": n_names,
            "factors": list(model.factor_names),
        }
    except Exception as exc:  # pragma: no cover - defensive: passenger must not crash the ride
        return {"skipped": f"risk step failed: {exc!r}"}


@dataclass(frozen=True)
class FoldStats:
    """The purged/embargo fold geometry a verdict was actually computed on (qs-shaj).

    Every experiment is scored on ``n_folds`` OOS test windows cut by
    :func:`quant.experiment.splits.purged_embargo_split`, but the harness used to keep that
    geometry to itself: the result carried one concatenated ``oos_returns`` series and nothing
    that said where one fold ended and the next began. So every pod that wanted a per-fold /
    worst-fold report had to RE-CUT the folds itself — and to re-cut it had to re-derive the
    embargo, which is ``max(lookback, holding)`` here but was hand-written at each call site.
    **Eleven pods derive this same quantity independently and five of them get a different
    number** (qs-shaj: podD 60 vs 20, podE 20 vs 5, podF/podF2/podL 30 vs 20). Carrying the
    geometry WITH the result removes the second derivation entirely.

    **What that divergence does and does not mean** (measured, not assumed — an earlier draft of
    this docstring claimed a leak that does not exist, so the mechanism is spelled out here).
    ``purged_embargo_split`` applies ``embargo`` to the TRAIN side only: the test spans depend
    on ``n_folds`` and index length alone. And on the frozen path (``reestimate="none"``, which
    is every one of those eleven pods) :meth:`~quant.backtest.engine.VectorEngine.oos_returns`
    never consumes ``train`` at all — it computes the signal on ``bundle.loc[:test.max()]``.
    Measured on an 800-bar panel: embargo 5/20/60/90 give a byte-identical OOS series, and
    lookback 5/20/60 give an identical Sharpe, identical ``sharpes``, identical ``spans``. So a
    mismatched local embargo is **a mislabeled geometry, not a purge deficit** — the pods'
    per-fold numbers coincide with these today. Two channels make it bite anyway:

    * **Fold dropping.** A larger embargo empties the train side of the early folds and
      ``purged_embargo_split`` drops them. On a 120-bar index: embargo 5 → 5 folds, 60 → 4,
      90 → 2. A pod re-cutting at 60 against a harness cut of 20 then reports a per-fold list
      that does not correspond one-to-one with the folds its returns were built from.
    * **The walk-forward path.** With ``reestimate != "none"``,
      :func:`~quant.experiment.walk_forward.reestimate_oos_returns` DOES fit on ``train``
      (``select_params``), so there the embargo is a real purge and a wrong one is a real leak.
      Latent for these pods today; one ``reestimate=`` away from not being.

    The defect is therefore the drift hazard itself: one quantity, eleven derivations, five
    already disagreeing, feeding a ``worst_fold >= 0`` PASS clause.

    ``sharpes[i]`` is the annualized Sharpe of fold ``i`` from
    :func:`~quant.backtest.metrics.compute_metrics` on that fold's slice of the SAME
    post-financing OOS series the headline Sharpe uses — same statistic, same calendar, same
    cost and financing basis. **One caveat before treating it as strictly comparable**:
    ``compute_metrics`` takes an equity curve and differences it, so the fold's FIRST bar is
    consumed as the curve's origin and does not enter the fold Sharpe. That bar is the fold
    entry — the one carrying the rebalance cost out of the previous fold's book — so per-fold
    Sharpes are marginally kinder to entry cost than the headline, which only loses the first
    bar of the whole series. The formula is kept anyway because it is bit-identical to the
    ``_per_fold_sharpe`` every pod already ships, so migrating a pod onto this field does not
    silently restate its published numbers.

    ``worst_idx`` is the index of the lowest FINITE fold Sharpe. ``-1`` is an **in-band
    sentinel meaning "no fold has one"**, not an index — Python would read it as the last fold,
    so callers must test it explicitly before indexing ``sharpes``/``spans`` with it.

    ``sharpes[i]`` is ``nan``, never ``0.0``, when the fold cannot support the statistic (fewer
    than 3 finite observations, or zero dispersion): a zero there reads as "a real, mediocre
    fold" and would rank a flat fold ABOVE a genuinely losing one in a worst-fold gate.

    ``n_folds`` is the REALIZED fold count (``len(spans)``), which can be smaller than the
    ``n_folds=`` that was requested — the fold-dropping channel above. ``embargo`` is the row
    count that was purged from train, i.e. ``max(lookback, holding)``.

    **Migration boundary.** ``sharpes`` describes the harness's own scored OOS series. A pod
    reporting folds of a DERIVED series — podL's excess-over-benchmark arm, podI's
    cross-sectional sub-book — cannot read ``sharpes`` for those; it should slice its own series
    with ``spans``, which is series-agnostic and is the part that removes the re-derivation.

    Every field is a plain builtin / ``pd.Timestamp``, so the whole record pickles across the
    ``joblib``/loky boundary that :class:`PrecomputedExperiment` has to survive.

    See also ``detail["param_drift"]``'s ``oos_sharpe`` column (walk-forward path only), which
    is a DIFFERENT per-fold Sharpe: pre-financing, computed straight off the fold return series
    (``quant.experiment.walk_forward._sharpe``) including its first bar. Two per-fold Sharpes in
    one ``detail`` is exactly the duplication this class exists to remove, so the two are
    cross-referenced rather than left to be discovered by whoever diffs them.
    """

    spans: list[tuple[pd.Timestamp, pd.Timestamp]]
    sharpes: list[float]
    worst_idx: int
    n_folds: int
    embargo: int


def _fold_stats(
    index: pd.Index,
    oos: pd.Series,
    *,
    n_folds: int,
    embargo: int,
    periods_per_year: int,
) -> FoldStats:
    """Cut the same folds the engine was handed and score ``oos`` on each of them.

    Uses :func:`quant.experiment.splits.purged_embargo_split` with the identical
    ``n_folds``/``embargo`` the engine received, so the spans are the engine's own test windows
    rather than a second, hand-rolled geometry (the qs-shaj failure mode). A custom
    :class:`~quant.backtest.engine.BacktestEngine` that cuts folds some other way is the one
    case where these spans describe the harness's declared geometry rather than the engine's;
    the shipped ``VectorEngine`` / walk-forward paths both call the very same splitter.

    This runs inside the mandatory chokepoint, so it must not invent a new way for
    ``run_experiment`` to die on a bundle the engine itself would have survived — hence the
    explicit index check and the label-slice (not ``reindex``) below.
    """
    if not isinstance(index, pd.DatetimeIndex):
        # pd.DatetimeIndex(RangeIndex(5)) does not fail — it reads the ints as a nanosecond
        # epoch and hands back five 1970-01-01 timestamps. Spans built from that are fiction
        # that looks like data, which is worse than a crash. Refuse instead.
        raise TypeError(
            f"fold spans need a DatetimeIndex, got {type(index).__name__} — coercing would "
            "fabricate 1970-epoch timestamps rather than fail"
        )
    spans: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    sharpes: list[float] = []
    for _train, test in purged_embargo_split(index, n_folds=n_folds, embargo=embargo):
        lo, hi = pd.Timestamp(test[0]), pd.Timestamp(test[-1])
        spans.append((lo, hi))
        # label slice, NOT reindex: a fold is contiguous, and `oos.reindex(test)` raises
        # `cannot reindex on an axis with duplicate labels` on a bundle with a repeated
        # timestamp — which VectorEngine itself tolerates and data_quality_gate does not check,
        # so reindex here would newly kill experiments that ran fine before this field existed
        # (a hand-assembled/resampled bundle can reach it).
        # Known edge, stated rather than hidden: `.loc` is inclusive on BOTH ends, so a
        # duplicate timestamp landing exactly on a fold boundary is counted once by each
        # neighbouring fold (measured: len=181 index with a dup at position 107 -> folds 0 and 1
        # each score 19 rows instead of 18). Both copies are inside OOS test windows
        # (`train.max() < test.min()` holds for every fold), so this contaminates two per-fold
        # statistics by one bar each — it is not lookahead, and it is strictly better than the
        # outright crash the reindex form gave the same bundle.
        seg = oos.loc[lo:hi].dropna()
        if len(seg) < 3:
            sharpes.append(float("nan"))  # too short to be a statistic — say so, don't say 0.0
            continue
        fold = compute_metrics((1 + seg).cumprod(), periods_per_year=periods_per_year)
        # compute_metrics reports 0.0 for a zero-dispersion book (a flat fold); that is a
        # legitimate reading of "no risk-adjusted information" but a terrible one for a
        # worst-fold gate, which would rank it ABOVE a genuinely negative fold. nan instead.
        std = float(fold.returns.std()) if len(fold.returns) else float("nan")
        sharpes.append(float(fold.sharpe) if std > 0 else float("nan"))
    # a nan fold must never WIN the worst slot — min() over a list containing nan is
    # order-dependent, which is how "the worst fold" could silently become "the first fold".
    finite = [i for i, s in enumerate(sharpes) if not math.isnan(s)]
    worst_idx = min(finite, key=lambda i: sharpes[i]) if finite else -1
    return FoldStats(
        spans=spans,
        sharpes=sharpes,
        worst_idx=worst_idx,
        n_folds=len(spans),
        embargo=int(embargo),
    )


@dataclass
class ExperimentResult:
    exp_id: str
    verdict: str
    sharpe: float
    gates: list[GateResult] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class PrecomputedExperiment:
    """Stage A output (qs-u201): the embarrassingly-parallel ~99% of ``run_experiment`` — OOS
    returns plus every gate that does not read the ledger.

    Produced by :func:`precompute_experiment`. Touches only ``signal_fn``/``bundle``, never the
    ledger — safe to compute in a worker process. Consumed by :func:`finish_experiment` (stage
    B): the family_history charge, the DSR/net-gain gate, and the ledger write, which ARE a
    strict write-order dependency (``family_history`` sums every prior ledger row of the same
    family — see ``quant.experiment.ledger.family_history``) and must run serially, one
    candidate at a time, in the batch's declared order — never completion order. That is the
    split ``quant.experiment.alpha_queue.run_queue`` uses: a worker pool runs
    ``precompute_experiment`` per candidate (any order, any process); the main process runs
    ``finish_experiment`` on the results ONE AT A TIME in queue order.

    Every field here is picklable (plain dataclasses / pandas / dict / list) — required to
    cross a ``joblib``/loky process boundary. Deliberately does NOT carry ``oos_weights`` /
    ``oos_asset_rets`` (the full per-asset panels): everything stage B needs from them
    (``trade_summary``, ``net_exposure``, the realized-beta gate) is already reduced to small
    values here, so the parallel round-trip pickles a few series/floats, not a ~350MB panel.
    """

    exp_id: str
    family: str
    stack: str
    arm: str
    #: qs-pg3r: which cost tier this experiment assumed. Persisted so dispersion can be **estimated
    #: per tier** -- the Sharpe spread from running one strategy under five cost tiers is
    #: **deterministic**, not sampling noise.
    cost_scenario: str
    market: str | None
    lookback: int
    holding: int
    n_trials: int
    periods_per_year: int
    oos: pd.Series
    sharpe: float
    metrics: BacktestResult
    trade_summary: dict[str, Any]
    turnover_ann: float
    financing: FinancingCharge
    # every FAIL-capable / advisory gate that does NOT read the ledger AND that
    # run_experiment historically placed BEFORE the ledger-dependent gates: data_quality,
    # truncation_invariance(s), trade_mode(s), decay (advisory, only when reestimate!="none").
    # coverage/beta are computed here too (no ledger dependency) but held in their OWN fields
    # below, not appended here — run_experiment historically built them AFTER dsr/crowding,
    # and a golden gate-report test pins that exact order; finish_experiment reproduces it by
    # inserting pre.coverage_gate / pre.beta_gate at the same point dsr/crowding land.
    gates: list[GateResult]
    coverage_gate: GateResult  # scoring_coverage_gate(...) — .detail has oos_start/end/n_bars
    beta_gate: GateResult  # realized_beta_gate(...) — .detail has realized_beta/eligible
    market_returns: pd.Series  # EW proxy — tearsheet benchmark AND the beta gate's benchmark
    net_exposure: float  # mean signed sum of oos_weights — tearsheet financing disclosure
    use_overlay_bench: bool  # stack == "overlay" and benchmark is not None
    bench_oos: pd.Series | None  # precomputed benchmark OOS returns when use_overlay_bench
    min_delta_sharpe: float
    overlay_claim: str
    oos_weights: pd.DataFrame
    risk_detail: dict[str, Any] | None
    param_drift: pd.DataFrame | None
    decay_detail: dict[str, object] | None
    reestimate: ReestimateArg
    #: qs-shaj: the fold geometry these returns were scored on — computed HERE (stage A), where
    #: the embargo is derived, and carried to stage B so it reaches ``detail["folds"]`` without
    #: anyone downstream re-deriving it. Picklable like every other field on this dataclass.
    folds: FoldStats
    # qs-h5vb: the catalog factor ids this run was built from — the shared key that lets
    # join_ledger_status find a run by WHAT it used, not by how its family was spelled.
    factor_ids: tuple[str, ...] = ()


def precompute_experiment(
    signal_fn: SignalFn | None,
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    lookback: int,
    holding: int,
    n_trials: int,
    exp_id: str | None = None,
    periods_per_year: int | None = None,
    fee_bps: float | pd.DataFrame | None = None,
    cost_scenario: str | None = None,
    cost_model: CostModel | None = None,
    n_folds: int = 5,
    construct: ConstructArg = None,
    engine: BacktestEngine = _DEFAULT_ENGINE,
    market: str | None = None,
    declared_mode: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
    beta_window: int = 126,
    beta_threshold: float = 0.15,
    stack: str | None = None,
    arm: str = "strategy",
    financing_rate: float | pd.Series | None = None,
    carry: CarryConvention | None = None,
    risk_report: bool = False,
    benchmark: SignalFn | pd.Series | None = None,
    min_delta_sharpe: float = 0.0,
    overlay_claim: Literal["sharpe", "tail"] = "sharpe",
    reestimate: ReestimateArg = "none",
    signal_factory: Callable[..., SignalFn] | None = None,
    param_grid: Mapping[str, Sequence[Any]] | None = None,
    target_events: Mapping[str, tuple[str, str]] | Sequence[str] | None = None,
    factor_ids: Sequence[str] = (),
) -> PrecomputedExperiment:
    """Stage A (qs-u201): every ``run_experiment`` input except the three stage-B/ledger args
    (``ledger_root``, ``use_ledger_trials``, ``notify`` — :data:`STAGE_B_KWARGS`). Pass the
    result to :func:`finish_experiment` for the same :class:`ExperimentResult`
    ``run_experiment`` would have produced — ``run_experiment`` IS
    ``finish_experiment(precompute_experiment(...))``, the split is purely internal structure.
    """
    exp_id = exp_id or uuid.uuid4().hex[:12]
    # Strategy-stack layer (alpha/overlay/book): the experiment declares what it claims -- a
    # stock-selection/timing edge, a risk overlay, or a portfolio assembly. If omitted it is
    # backfilled from the family name (legacy compat). The scoreboard groups by layer, so an
    # overlay's beta + risk-control Sharpe no longer shares a board with cross-sectional alpha.
    # See ledger.STACKS / ADR-0001 for the values.
    if stack is not None and stack not in ledger.STACKS:
        raise ValueError(f"stack must be one of {ledger.STACKS}, got {stack!r}")
    stack = stack or ledger.infer_stack(family)
    if arm not in ledger.ARMS:
        raise ValueError(f"arm must be one of {ledger.ARMS}, got {arm!r}")
    # qs-armc: an overlay claims *incremental* gain over a naked leg, so it has to name that
    # leg. Without ``benchmark=`` the harness silently falls back to DSR-vs-zero — and a
    # vol-scaled long equity position clears DSR-vs-zero on beta alone. That hole is how the
    # macro_vol_target cluster booked 7 PASS rows whose strategy arms score BELOW their own
    # un-overlaid `raw` control (0.782 vs 0.785, 0.796 vs 0.813, 0.879 vs 0.900). A control arm
    # is exempt: it *is* the naked leg, so it has nothing to be incremental to.
    if stack == "overlay" and benchmark is None and arm != "control":
        raise ValueError(
            f"family {family!r} is an overlay-stack experiment, which must declare the naked leg "
            "it improves on: pass benchmark=<SignalFn|pd.Series> so the verdict comes from "
            "overlay_net_gain_gate (ΔSharpe vs the benchmark, charged the same n_trials haircut) "
            "instead of DSR-vs-zero, which beta alone can clear. Register the naked leg itself "
            'with arm="control".'
        )
    if reestimate not in ("none", "once", "rolling"):
        raise ValueError(f"reestimate must be 'none'|'once'|'rolling', got {reestimate!r}")
    if reestimate != "none":
        if signal_factory is None or param_grid is None:
            raise ValueError("reestimate requires signal_factory and param_grid")
    elif signal_fn is None:
        raise ValueError("signal_fn is required when reestimate='none'")
    # qs-ctdi: this floor used to fire ONLY on the reestimate!='none' walk-forward path — a
    # FROZEN signal_fn chosen from a grid explored outside the harness (e.g. by hand, or by a
    # caller that doesn't route through quant.experiment.search.sweep) could declare any
    # n_trials it liked, including 1, with nothing checking it against the grid it was actually
    # picked from. Whenever a caller discloses that grid (``param_grid``, with or without
    # ``reestimate``), the same honest-accounting floor applies: n_trials can never undercut the
    # declared search size. Callers that never declare a grid are unaffected (unchanged from
    # before) — this closes the checkable half of the bypass, not the unknowable half (a grid
    # search the caller never tells the harness about at all has no structural fix).
    if param_grid is not None:
        _n_grid = len(grid_combinations(param_grid))
        if n_trials < _n_grid:
            raise ValueError(
                f"n_trials ({n_trials}) must be >= the declared parameter grid size "
                f"({_n_grid}) — the DSR gate is charged per grid candidate the signal was "
                "chosen from"
            )
    # annualization: an explicit periods_per_year wins; else derive it from the named market's
    # trading calendar (crypto 365 / FX 252 / A-share ≈243 / US ≈252); else fall back to 252.
    if periods_per_year is None:
        periods_per_year = 252
        if market is not None:
            try:
                periods_per_year = daily_periods_per_year(
                    str(market_config(market).get("calendar", ""))
                )
            except Exception:
                periods_per_year = 252
    embargo = max(int(lookback), int(holding))
    # Cost basis: an explicit ``cost_model`` wins for the non-reestimate ``VectorEngine`` path;
    # else ``fee_bps`` / ``cost_scenario`` / academic 5.0 default via resolve → as_cost_model.
    # Existing experiments (no fee_bps, no cost_scenario, no cost_model) stay byte-for-byte
    # unchanged (FlatCost(5.0)). ``fee_bps`` is always resolved too (byte-stable) because the
    # walk-forward re-estimation path (``reestimate!="none"``) calls ``reestimate_oos_returns``,
    # which does not yet accept ``cost_model`` (qs-1yp.19 scope is the primary VectorEngine path
    # only) — an explicit ``cost_model`` combined with ``reestimate!="none"`` is silently unused
    # by the walk-forward sub-calls; pass ``fee_bps=``/``cost_scenario=`` there instead.
    from quant.backtest.costs import as_cost_model

    fee_bps = resolve_fee_bps(fee_bps, market=market, scenario=cost_scenario)
    fee = fee_bps / 10_000.0  # float -> fraction, or (date x asset) bps panel -> fraction panel
    if cost_model is None:
        cost_model = as_cost_model(fee_bps)
    close = bundle["close"]

    # qs-e1nu.2: the two hooks that shape a signal into the book actually traded, resolved ONCE
    # here and used by both the frozen and the walk-forward path below.
    #
    #   user_construct    the caller's shaping layer(s) — vol-target, turnover reduction, a
    #                     drawdown guard. Part of the INTENDED book (the one the trade_mode gate
    #                     judges), because it is the caller's own idea of what to trade.
    #   market_construct  the named market's physics — A-share no-short / price limits. Applied
    #                     strictly AFTER the caller's, and applied whenever ``market`` is named.
    #
    # That second "whenever" is the fix. These used to be one slot: enforcement ran only `if
    # market is not None and construct is None`, so passing ANY construct — even an identity —
    # silently switched off the A-share rules while the ledger row still said `market=cn.stock`.
    # Two alpha modules had grown their own re-application of enforce to work around it. Being a
    # composition rather than a slot, the caller cannot take the market's turn by accident.
    user_construct: ConstructFn | None = _normalize_construct(construct)
    market_construct: ConstructFn | None = (
        # Declared hedge legs (an index-futures short against an A-share basket) trade where the
        # single-name rules do not reach, so they stay exempt — the exemption moves onto
        # ``as_construct`` rather than being re-derived at each call site.
        MarketStructure.from_market(market).as_construct(hedge_cols=hedge_cols)
        if market is not None
        else None
    )

    # Optional walk-forward re-estimation (qs-rp0): wrap the caller's factory so construct +
    # market enforce apply to every fold's selected params the same way the frozen-signal path
    # composes them once. Every grid candidate feeds the leak/trade_mode gates.
    param_drift: pd.DataFrame | None = None
    active_factory: Callable[..., SignalFn] | None = None
    probe_intended_signal: SignalFn | None = None
    grid_intended_signals: list[SignalFn] = []
    grid_effective_signals: list[SignalFn] = []
    if reestimate != "none":
        assert signal_factory is not None and param_grid is not None
        _raw_factory = signal_factory
        _effective_construct = compose_constructs(user_construct, market_construct)

        def intended_factory(**params: Any) -> SignalFn:
            raw = _raw_factory(**params)

            def intended(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
                return user_construct(raw(b), b) if user_construct is not None else raw(b)

            return intended

        def active_factory(**params: Any) -> SignalFn:
            raw = _raw_factory(**params)

            def enforced(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
                return _effective_construct(raw(b), b)

            return enforced

        combinations = grid_combinations(param_grid)
        grid_intended_signals = [intended_factory(**params) for params in combinations]
        grid_effective_signals = [active_factory(**params) for params in combinations]
        probe_intended_signal = grid_intended_signals[0]
        signal_fn = grid_effective_signals[0]

    # The constructor (vol-target / turnover-reduction) is composed with the raw signal into the
    # `intended_signal`: the book you MEANT to trade, before market physics constrain it. A leaky
    # constructor fails the truncation gate just as a leaky signal does. construct=None is the
    # identity, so behavior is byte-for-byte unchanged from before the hook existed.
    assert signal_fn is not None  # narrowed: required, or built from factory probe above
    intended_signal: SignalFn = probe_intended_signal or signal_fn
    if reestimate == "none" and user_construct is not None:
        _user = user_construct

        def intended_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return _user(signal_fn(b), b)

    # `market=` is the single source of market structure: naming it applies the no-short /
    # price-limit rules to the traded book as the LAST step — after the caller's construct, never
    # instead of it — so a caller names the market once for annualization, the trade_mode gate,
    # AND enforcement, instead of also re-passing MarketStructure.from_market(market) as a
    # construct (the two could silently disagree). Permissive markets (US / crypto / FX:
    # allow_short, no price limit) make enforce a no-op, so only A-shares are affected.
    effective_signal: SignalFn = signal_fn if reestimate != "none" else intended_signal
    if reestimate == "none" and market_construct is not None:
        _enforce = market_construct

        def effective_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return _enforce(intended_signal(b), b)

    gated_effective_signals = grid_effective_signals or [effective_signal]
    gates: list[GateResult] = [data_quality_gate(close)]
    gates.extend(
        # qs-owbg: `holding` doubles as the caller's declared rebalance/holding cadence —
        # the gate sweeps a full holding-bar cycle of truncation boundaries so a
        # period-rebalanced, ffilled book can't hide a lookahead behind calendar-phase luck.
        truncation_invariance_gate(candidate_signal, bundle, holding=holding)
        for candidate_signal in gated_effective_signals
    )
    # capability awareness runs on the INTENDED (pre-enforce) book: shorting a no-short market
    # FAILs here even though `effective_signal` would trade it long-only — so an un-achievable
    # L/S headline surfaces instead of being silently enforced away.
    if market is not None:
        gated_intended_signals = grid_intended_signals or [intended_signal]
        gates.extend(
            trade_mode_gate(
                candidate_signal(bundle),
                MarketStructure.from_market(market),
                declared=declared_mode,
                hedge_cols=hedge_cols,
            )
            for candidate_signal in gated_intended_signals
        )

    if reestimate != "none":
        assert active_factory is not None and param_grid is not None
        mode: ReestimateMode = "once" if reestimate == "once" else "rolling"
        oos, oos_weights, oos_asset_rets, param_drift = reestimate_oos_returns(
            active_factory,
            bundle,
            grid=param_grid,
            n_folds=n_folds,
            embargo=embargo,
            fee=fee,
            mode=mode,
            periods_per_year=periods_per_year,
        )
    else:
        oos, oos_weights, oos_asset_rets = engine.oos_returns(
            effective_signal, bundle, n_folds=n_folds, embargo=embargo, cost_model=cost_model
        )
    # qs-be5w: charge financing on net exposure BEFORE anything scores these returns, so the
    # Sharpe every gate reads is a genuine EXCESS Sharpe. A dollar-neutral book pays ~nothing by
    # construction (the charge is proportional to net exposure), so this needs no opt-out — which
    # is the point: it cannot be forgotten. Measured cost of it having been a WARN: risk_parity
    # sat in the ledger as a PASS at 0.944 while running +1.00 net exposure, i.e. paying away
    # 0.437 of Sharpe it never booked.
    _rate: float | pd.Series | None = financing_rate
    if _rate is None:
        _rate, _ = short_rate_series(oos.index)  # data layer resolves WHAT the rate was
    # qs-kuuy.9: ``carry`` charges each leg by its own asset class (equity price index credits
    # its dividend, an FX index earns the rate differential, an excess-return series pays no
    # financing); ``None`` keeps the single-rate-on-net-exposure charge above.
    financing = financing_charge(
        oos_weights,
        oos.index,
        periods_per_year=periods_per_year,
        annual_rate=_rate,
        carry=carry,
    )
    oos = (oos - financing.cost.reindex(oos.index).fillna(0.0)).astype(float)
    metrics = compute_metrics((1 + oos).cumprod(), periods_per_year=periods_per_year)
    sharpe = metrics.sharpe
    trades = trades_from_weights(oos_weights, oos_asset_rets)
    trade_summary = trade_stats(trades)
    # qs-igbe: annualized turnover — sum|Δw| per bar, annualized. Nothing recorded this before,
    # which is how a book that *declared* a monthly rebalance (holding=21) but recomputed its
    # inverse-vol weights EVERY DAY ran at 23.9x annual turnover unnoticed, paying away 0.19 of
    # Sharpe (gross 0.296 -> net 0.105 at 3bps). `holding=` only tells the engine how often it MAY
    # trade; it does not pin the weights. A net Sharpe whose turnover is unstated is not readable,
    # so this travels with every verdict from here on.
    turnover_ann = (
        float(oos_weights.diff().abs().sum(axis=1).mean() * periods_per_year)
        if not oos_weights.empty
        else float("nan")
    )
    decay_detail = (
        sharpe_decay(oos, periods_per_year=periods_per_year) if param_drift is not None else None
    )
    if param_drift is not None:
        # Advisory: rolling/once paths surface OOS half-life decay next to DSR (scout AC).
        gates.append(decay_gate(oos, periods_per_year=periods_per_year, blocking=False))

    # qs-u201: the overlay net-gain gate's benchmark OOS run is the second CPU-heavy backtest
    # a caller can ask for (another engine.oos_returns pass) — precompute it here (stage A)
    # even though the GATE itself (needs effective_trials, only known after the ledger charge)
    # is built in finish_experiment (stage B). Deciding use_overlay_bench needs no ledger.
    use_overlay_bench = stack == "overlay" and benchmark is not None
    bench_oos: pd.Series | None = None
    if use_overlay_bench:
        assert benchmark is not None  # narrowed by use_overlay_bench
        if callable(benchmark):
            bench_oos, _, _ = engine.oos_returns(
                benchmark, bundle, n_folds=n_folds, embargo=embargo, cost_model=cost_model
            )
        else:
            bench_series: pd.Series = benchmark
            bench_oos = bench_series.reindex(oos.index)

    # qs-qqk: the scoring window is NOT the panel window (see scoring_coverage_gate docstring).
    # No ledger dependency — computed here (stage A) but NOT appended to `gates` yet:
    # run_experiment historically built this gate AFTER dsr/crowding, and a golden gate-report
    # test pins the exact order, so finish_experiment inserts it at that same position.
    coverage_gate = scoring_coverage_gate(
        oos.index, target_events=target_events or (), data_index=close.index
    )

    # qs-d847: automatic causal realized-beta report for cross-sectional long/short books
    # (v0.4 lesson — dollar-neutral != beta-neutral). No ledger dependency. Same ordering note
    # as coverage_gate above — appended by finish_experiment, not here.
    market_returns = close.pct_change(fill_method=None).mean(axis=1)
    beta_gate = realized_beta_gate(
        oos,
        market_returns,
        oos_weights,
        window=beta_window,
        threshold=beta_threshold,
        declared_mode=declared_mode,
        hedge_cols=hedge_cols,
    )

    # qs-mrf2: the financing half of the report — MEASURED from the realized OOS weights, never
    # declared by the caller. No ledger dependency; the tearsheet itself (needs effective_trials)
    # is built in finish_experiment.
    _net_exposure = float(net_exposure(oos_weights).mean())

    # Opt-in F1 fit + F3 attribution on the realized OOS book (risk_report=True). No ledger
    # dependency — degrades to {"skipped": <reason>} rather than crashing (see
    # _risk_report_detail); finish_experiment derives the two ledger columns from this.
    risk_detail: dict[str, Any] | None = None
    if risk_report:
        risk_detail = _risk_report_detail(market, bundle, oos_weights, periods_per_year)

    # qs-shaj: the fold geometry, recorded where the embargo is DERIVED rather than re-derived
    # downstream. `oos` here is the post-financing series every gate scores, so a fold Sharpe
    # read off this record is on the same basis as the headline.
    folds = _fold_stats(
        close.index, oos, n_folds=n_folds, embargo=embargo, periods_per_year=periods_per_year
    )

    return PrecomputedExperiment(
        cost_scenario=str(cost_scenario or "default"),
        exp_id=exp_id,
        family=family,
        stack=stack,
        arm=arm,
        market=market,
        lookback=int(lookback),
        holding=int(holding),
        n_trials=int(n_trials),
        periods_per_year=int(periods_per_year),
        oos=oos,
        sharpe=float(sharpe),
        metrics=metrics,
        trade_summary=trade_summary,
        turnover_ann=turnover_ann,
        financing=financing,
        gates=gates,
        coverage_gate=coverage_gate,
        beta_gate=beta_gate,
        market_returns=market_returns,
        net_exposure=_net_exposure,
        use_overlay_bench=use_overlay_bench,
        bench_oos=bench_oos,
        min_delta_sharpe=min_delta_sharpe,
        overlay_claim=overlay_claim,
        oos_weights=oos_weights,
        risk_detail=risk_detail,
        param_drift=param_drift,
        decay_detail=decay_detail,
        reestimate=reestimate,
        folds=folds,
        factor_ids=tuple(factor_ids),
    )


def finish_experiment(
    pre: PrecomputedExperiment,
    *,
    ledger_root: Path,
    use_ledger_trials: bool = True,
    notify: NotificationManager | None = None,
    source_script: str | None = None,
) -> ExperimentResult:
    """Stage B (qs-u201): family_history charge, DSR/net-gain gate, ledger write.

    The serial, cheap ~1% of ``run_experiment`` — but the part that MUST run in queue order.
    ``family_history`` sums every PRIOR ledger row of the family (:func:`quant.experiment.
    ledger.family_history`) and ``crowding_warn`` reads the ledger's current row count for the
    family — both read-then-charge on the shared ledger, so calling this function for the same
    family out of order (or from concurrent processes that each read before any sibling has
    written) silently under-charges the Deflated Sharpe gate (the qs-u201 bug). Callers that
    need parallelism (``quant.experiment.alpha_queue.run_queue``) run
    :func:`precompute_experiment` in a worker pool and then call THIS function from the main
    process, one candidate at a time, in the batch's declared order.

    ``source_script`` (qs-6yyk.25): the repo-relative path of the top-level script attributed
    to this run, or ``None`` — see :func:`_resolve_source_script`. Only :func:`run_experiment`
    fills this in automatically; callers that split the stages themselves (``run_queue``) get
    ``None`` unless they pass it explicitly, since a batch runner's "caller script" is a
    judgment call this function should not make on their behalf.
    """
    exp_id = pre.exp_id
    family = pre.family
    gates: list[GateResult] = list(pre.gates)

    # Cumulative DSR (BACKLOG, top framework priority): charge the gate with EVERY trial this direction
    # ever spent, not just this call's sweep — prior runs live in the append-only ledger.
    # The realized Sharpe dispersion of those runs replaces the analytic null when deep
    # enough (≥3 runs). Fresh ledgers (every test's tmp_path) have zero history, so the
    # default is byte-identical there; use_ledger_trials=False restores the local count.
    effective_trials = int(pre.n_trials)
    realized_sr_std: float | None = None
    if use_ledger_trials:
        prior_trials, realized_sr_std = ledger.family_history(
            ledger_root, family, exclude_exp_id=exp_id
        )
        effective_trials = int(pre.n_trials) + prior_trials

    # Overlay + explicit naked benchmark → net-gain gate (ΔSharpe / recorded ΔMaxDD).
    # Otherwise keep the historical DSR-vs-zero path byte-identical (qs-oqi AC).
    dsr: GateResult | None = None
    net_gain: GateResult | None = None
    if pre.use_overlay_bench and pre.overlay_claim == "tail":
        # qs-32gd: the overlay DECLARED it is making a tail claim, so it is judged on the tail —
        # never as a fallback after the Sharpe question went against it. That ordering is the
        # whole safeguard: a criterion you can switch to after seeing the answer is not a gate.
        assert pre.bench_oos is not None
        gates.append(
            tail_gain_gate(
                pre.oos,
                pre.bench_oos,
                pre.oos_weights.abs().sum(axis=1),
                n_trials=effective_trials,
            )
        )
    elif pre.use_overlay_bench:
        assert pre.bench_oos is not None  # narrowed by use_overlay_bench
        # qs-ctdi: overlay+benchmark used to skip multiple-testing accounting entirely (the
        # net-gain gate took no n_trials). Charge the SAME cumulative-DSR trials/dispersion the
        # alpha-stack path would have paid.
        net_gain = overlay_net_gain_gate(
            pre.oos,
            pre.bench_oos,
            min_delta_sharpe=pre.min_delta_sharpe,
            periods_per_year=pre.periods_per_year,
            n_trials=effective_trials,
            trials_sr_std=realized_sr_std,
        )
        gates.append(net_gain)
    else:
        dsr = deflated_sharpe_gate(
            pre.oos,
            effective_trials,
            periods_per_year=pre.periods_per_year,
            trials_sr_std=realized_sr_std,
        )
        gates.append(dsr)
    gates.append(crowding_warn(family, root=ledger_root))
    # qs-u201: coverage/beta were computed in stage A (no ledger dependency) but held out of
    # pre.gates so they land HERE — the exact position run_experiment always built them at,
    # pinned by tests/integration/test_strategy_golden_e2e.py::test_gate_report_golden.
    gates.append(pre.coverage_gate)
    gates.append(pre.beta_gate)

    # qs-kuuy.6: MANDATORY standardized benchmark-relative Tearsheet for every gated strategy.
    # qs-mrf2: net_exposure travels with it (financing disclosure). The report is a passenger:
    # any failure (e.g. <2 aligned observations) skips the tearsheet without crashing the ride.
    # ``report_gate``/``financing_gate`` are WARN-only so they can never flip a PASS/REJECT
    # verdict — only Severity.FAIL blocks (see ``blocked`` below).
    tearsheet_summary: dict[str, Any] | None = None
    try:
        _ts = strategy_tearsheet(
            pre.oos,
            benchmark=pre.market_returns,
            family=family,
            n_trials=effective_trials,
            periods_per_year=pre.periods_per_year,
            net_exposure=pre.net_exposure,
            financing_rate=pre.financing.mean_rate,  # disclosure only; returns already charged
        )
        tearsheet_summary = _ts.summary()
        gates.append(report_gate(_ts))
        gates.append(financing_gate(_ts))
    except Exception:  # pragma: no cover - defensive: the report is a passenger, not the ride
        tearsheet_summary = None

    blocked = any(g.severity is Severity.FAIL for g in gates)
    verdict = "REJECT" if blocked else "PASS"

    risk_ledger: dict[str, Any] = {}
    if pre.risk_detail is not None and "factor_share" in pre.risk_detail:
        risk_ledger = {
            "risk_factor_share": float(pre.risk_detail["factor_share"]),
            "risk_top_factor": str(pre.risk_detail["top_factor"]),
        }

    ledger_row: dict[str, Any] = {
        "exp_id": exp_id,
        "family": family,
        # qs-6yyk.25: which script produced this row, or None when not attributable — see
        # _resolve_source_script. Schema-tolerant (union_by_name), so pre-existing rows read
        # NULL here, same pattern as turnover_ann/ts_* above.
        "source_script": source_script,
        "stack": pre.stack,
        "arm": pre.arm,
        "overlay_claim": pre.overlay_claim,
        "market": str(pre.market) if pre.market else "",
        "verdict": verdict,
        "sharpe": float(pre.sharpe),
        # qs-un46: how many bars this sharpe was computed on. Previously one row held two
        # Sharpes -- the full-sample `sharpe` and `ts_sharpe` over only the benchmark-overlap
        # period -- and **only the latter** carried `ts_n_obs`, so they looked like peers while
        # using different bases, and a reader of a PASS could not answer "which basis is this
        # 0.675". Note this number is `len(oos) - 1`: `compute_metrics` takes an equity round trip
        # (`(1+oos).cumprod()` then `pct_change().dropna()`) that drops the first bar, while the
        # DSR gate takes the raw `oos` (N bars). The two should be seen, not flattened -- flattening
        # means changing the Sharpe implementations in four modules, which is the remaining
        # half of this ticket.
        "n_obs": len(pre.metrics.returns),
        "lookback": int(pre.lookback),
        "holding": int(pre.holding),
        # local count on purpose: family_history SUMS this column across runs, so the
        # stored value must be this run's own budget (the effective figure is derived).
        "n_trials": int(pre.n_trials),
        "n_trials_effective": effective_trials,
        # scope marker (qs-dgj fix): a family-union row's effective was already written with the
        # whole alias-union history absorbed, so the read side can safely take max; local
        # (use_ledger_trials=False) holds only this run's budget and must never be read as full
        # charging.
        "n_trials_effective_scope": "family-union" if use_ledger_trials else "local",
        # qs-psrppy: the calendar the Sharpe/DSR were computed on. Without it a later change to
        # the gate's math cannot be audited against history — the PSR ppy fix had to reconstruct
        # this column from `market` by hand, and the 25 legacy PASS rows that carry neither a
        # market nor a probability stayed permanently unauditable.
        "periods_per_year": int(pre.periods_per_year),
        "dsr_prob": float(dsr.detail.get("prob", float("nan")))
        if dsr is not None
        else (
            float(net_gain.detail.get("prob", float("nan")))
            if net_gain is not None
            else float("nan")
        ),
        "realized_beta": float(pre.beta_gate.detail.get("realized_beta", float("nan"))),
        "realized_beta_eligible": bool(pre.beta_gate.detail.get("eligible", False)),
        # qs-qqk: the REALIZED scoring interval, queryable. Reading a ledger row's panel span
        # as its scoring span is how a 2004→2026 study got reported as covering 2008 GFC.
        "oos_start": pre.coverage_gate.detail["oos_start"],
        "oos_end": pre.coverage_gate.detail["oos_end"],
        "oos_n_bars": pre.coverage_gate.detail["oos_n_bars"],
        # qs-h5vb: list column; legacy rows read NULL under union_by_name.
        "factor_ids": list(pre.factor_ids),
        **(
            {
                "delta_sharpe": float(net_gain.detail.get("delta_sharpe", float("nan"))),
                "benchmark_sharpe": float(net_gain.detail.get("benchmark_sharpe", float("nan"))),
                "delta_max_dd": float(net_gain.detail.get("delta_max_dd", float("nan"))),
            }
            if net_gain is not None
            else {}
        ),
        **{f"gate_{g.name}": g.severity.value for g in gates},
        **risk_ledger,
        # freqtrade-comparison A7: trade_summary was already computed (stage A) and exposed
        # via detail["trades"], but never reached cross-run memory — so the ledger couldn't be
        # filtered/sorted by win rate or profit factor. Schema-tolerant (union_by_name in
        # ledger.load_ledger), so pre-existing rows just read NULL here.
        "turnover_ann": pre.turnover_ann,
        # qs-be5w: what was charged, at what rate, from where — all three queryable.
        "financing_rate": pre.financing.mean_rate,
        "financing_drag_ann": pre.financing.drag_ann,
        "financing_source": pre.financing.source,
        # qs-kuuy.9: WHICH carry convention produced financing_drag_ann (net of any credit), the
        # credit side on its own, and the per-leg record (class / financed / mean weight / credit
        # coverage / source) — enough to re-derive the net number from the gross one.
        "carry_convention": pre.financing.convention,
        "carry_credit_ann": pre.financing.credit_ann,
        "carry_legs": pre.financing.legs_json(),
        **{f"trade_{k}": v for k, v in pre.trade_summary.items()},
        # qs-kuuy: the standardized benchmark-relative report must be QUERYABLE, not just live
        # in res.detail — a report you cannot sort/compare across runs is not a standard. Flat
        # ts_* columns (beta / alpha_ann / information_ratio / alpha_sharpe / var_95 / cvar_95 /
        # beta_dominated ...) so the scoreboard can rank on ALPHA instead of an absolute Sharpe
        # that may be mostly market beta. Schema-tolerant (union_by_name), so old rows read NULL.
        **(
            {f"ts_{k}": v for k, v in tearsheet_summary.items() if not isinstance(v, str)}
            if tearsheet_summary is not None
            else {}
        ),
    }
    ledger.record(ledger_row, root=ledger_root)
    # ADR-0004 sidecar: fire the tracking projection once, AFTER the ledger SoT write.
    # Default backend is null (no-op); any sink failure is swallowed and logged.
    emit_tracking(ledger_row)
    # Optional outbound alert (default None = CI quiet). Distinct from decay/daily notify.
    emit_notify(
        notify,
        experiment_verdict(exp_id=exp_id, family=family, verdict=verdict, sharpe=float(pre.sharpe)),
    )
    return ExperimentResult(
        exp_id,
        verdict,
        float(pre.sharpe),
        gates,
        {
            **({"risk": pre.risk_detail} if pre.risk_detail is not None else {}),
            # qs-kuuy.6: the standardized benchmark-relative report (ts.summary()); absent only
            # when the benchmark could not be built for this book shape (degraded, never crashed).
            **({"tearsheet": tearsheet_summary} if tearsheet_summary is not None else {}),
            # qs-qqk: the scoring window (and, if declared, whether the target event landed in
            # it) next to the returns, so a report built off `detail` cannot fall back on the
            # panel's span.
            "oos_coverage": pre.coverage_gate.detail,
            # qs-shaj: the fold geometry the verdict was computed on (:class:`FoldStats`) —
            # spans / per-fold Sharpe / worst fold / the embargo that cut them. A caller that
            # wants a per-fold report reads THIS instead of re-cutting the folds with an
            # embargo it re-derived by hand (five of eleven pods re-derived a different one).
            "folds": pre.folds,
            # legacy keys (backward-compat — existing tests / e2e read these directly)
            "max_dd": pre.metrics.max_drawdown,
            "trades": pre.trade_summary,
            # qs-igbe: annualized turnover travels with the result too, not just the ledger row —
            # a caller comparing two constructions must be able to read what each actually traded.
            "turnover_ann": pre.turnover_ann,
            "financing": {
                "rate": pre.financing.mean_rate,
                "drag_ann": pre.financing.drag_ann,
                "net_exposure": pre.financing.mean_net_exposure,
                "source": pre.financing.source,
                "convention": pre.financing.convention,
                "credit_ann": pre.financing.credit_ann,
                "legs": pre.financing.legs,
            },
            # the full already-computed metric set + the family tag, previously thrown away
            "family": family,
            "metrics": pre.metrics.summary(),
            # the concatenated OOS portfolio return series — lets regime/benchmark analysis
            # run on the experiment's actual gated returns (quant.backtest.regime/benchmark)
            "oos_returns": pre.oos,
            **(
                {
                    "param_drift": pre.param_drift,
                    "sharpe_decay": pre.decay_detail,
                    "reestimate": pre.reestimate,
                }
                if pre.param_drift is not None
                else {}
            ),
        },
    )


def run_experiment(
    signal_fn: SignalFn | None,
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    lookback: int,
    holding: int,
    n_trials: int,
    ledger_root: Path,
    periods_per_year: int | None = None,
    fee_bps: float | pd.DataFrame | None = None,
    cost_scenario: str | None = None,
    cost_model: CostModel | None = None,
    n_folds: int = 5,
    exp_id: str | None = None,
    construct: ConstructArg = None,
    engine: BacktestEngine = _DEFAULT_ENGINE,
    market: str | None = None,
    declared_mode: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
    beta_window: int = 126,
    beta_threshold: float = 0.15,
    use_ledger_trials: bool = True,
    stack: str | None = None,
    arm: str = "strategy",
    financing_rate: float | pd.Series | None = None,
    carry: CarryConvention | None = None,
    risk_report: bool = False,
    benchmark: SignalFn | pd.Series | None = None,
    min_delta_sharpe: float = 0.0,
    overlay_claim: Literal["sharpe", "tail"] = "sharpe",
    reestimate: ReestimateArg = "none",
    signal_factory: Callable[..., SignalFn] | None = None,
    param_grid: Mapping[str, Sequence[Any]] | None = None,
    notify: NotificationManager | None = None,
    target_events: Mapping[str, tuple[str, str]] | Sequence[str] | None = None,
    factor_ids: Sequence[str] = (),
) -> ExperimentResult:
    """The mandatory chokepoint every backtest goes through — signature UNCHANGED by qs-u201.

    Internally exactly ``finish_experiment(precompute_experiment(...))`` (see module
    docstring); a single call behaves byte-for-byte as before the split. Batch runners that
    want the parallel half should call :func:`precompute_experiment` /
    :func:`finish_experiment` directly instead (``quant.experiment.alpha_queue.run_queue``).
    """
    pre = precompute_experiment(
        signal_fn,
        bundle,
        family=family,
        lookback=lookback,
        holding=holding,
        n_trials=n_trials,
        exp_id=exp_id,
        periods_per_year=periods_per_year,
        fee_bps=fee_bps,
        cost_scenario=cost_scenario,
        cost_model=cost_model,
        n_folds=n_folds,
        construct=construct,
        engine=engine,
        market=market,
        declared_mode=declared_mode,
        hedge_cols=hedge_cols,
        beta_window=beta_window,
        beta_threshold=beta_threshold,
        stack=stack,
        arm=arm,
        financing_rate=financing_rate,
        carry=carry,
        risk_report=risk_report,
        benchmark=benchmark,
        min_delta_sharpe=min_delta_sharpe,
        overlay_claim=overlay_claim,
        reestimate=reestimate,
        signal_factory=signal_factory,
        param_grid=param_grid,
        target_events=target_events,
        factor_ids=factor_ids,
    )
    return finish_experiment(
        pre,
        ledger_root=ledger_root,
        use_ledger_trials=use_ledger_trials,
        notify=notify,
        source_script=_resolve_source_script(),
    )
