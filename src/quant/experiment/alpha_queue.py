"""Data-agnostic alpha test queue — consumes AlphaDefs, runs the standard gate.

The queue never knows how an alpha was authored, and an alpha never knows how its data is
fetched or how it's gated. ``run_alpha`` resolves the alpha's declared data via the
provider registry, compiles its formula against that bundle, and runs the standard
``run_experiment`` gauntlet (IC/purged-CV/DSR/cost/market-structure), recording to the
ledger. Idempotent by :meth:`AlphaDef.content_id` so re-submitting an identical alpha (or
re-running the queue) never double-counts. The counterpart to the coupled
``research/alpha_factory.py`` — same honest funnel, but design and test are decoupled.

qs-u201: ``run_queue(n_jobs>1)`` splits each candidate's ``run_experiment`` into the two
stages ``quant.experiment.harness`` exposes — :func:`~quant.experiment.harness.
precompute_experiment` (OOS returns + non-ledger gates, embarrassingly parallel) and
:func:`~quant.experiment.harness.finish_experiment` (family_history charge, DSR/net-gain
gate, ledger write). A worker pool runs stage A per alpha in ANY order; the main process
runs stage B ONE AT A TIME in the batch's declared (queue) order — never completion order.
That is what makes ``n_jobs>1`` safe even when every alpha in the batch shares a ledger
family (the alpha-zoo shape: thousands of factors collapsed into ``alpha101``/``alpha191``),
which the old ``SameFamilyParallelError`` stopgap (PR #558) used to refuse outright because
the un-split ``run_experiment`` had no way to guarantee write order across processes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from quant.alpha.formulaic import FormulaError, compile_formula
from quant.alpha.library import get_library_registry, set_library_registry
from quant.alpha.providers import DataProvider, resolve_bundle
from quant.alpha.spec import AlphaDef
from quant.experiment.harness import (
    STAGE_B_KWARGS,
    ExperimentResult,
    PrecomputedExperiment,
    finish_experiment,
    precompute_experiment,
)
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import panel_signal


class SameFamilyParallelError(RuntimeError):
    """Retained for API compatibility (import sites / ``except`` clauses); never raised.

    Was the stopgap (PR #558, tracked as qs-u201): ``run_queue(n_jobs>1)`` refused a batch
    outright whenever two pending alphas shared a ledger family, because the un-split
    ``run_experiment`` had every gate (including the ledger-dependent ones) inside one
    function running in a worker process — parallel workers would each read the ledger
    before any sibling had written, silently under-charging the cumulative DSR gate (~3x
    higher P(real) measured on a 4-candidate campaign) and non-reproducibly (two identical
    parallel runs of an 8-alpha same-family batch charged ``[8,8,8,8,16,24,24,24]`` and
    ``[8,8,8,8,16,16,24,24]`` — the same input judged by two different gates).

    The real fix (qs-u201) split ``run_experiment`` into ``precompute_experiment`` (stage A,
    embarrassingly parallel, no ledger I/O) and ``finish_experiment`` (stage B, serial,
    ledger-dependent); ``run_queue`` now runs stage B in the main process, one candidate at
    a time, in queue order, regardless of ``n_jobs`` — so the reason this error existed is
    gone. The class stays importable (``quant.cli`` still names it in an ``except`` clause)
    so nothing that references it breaks; it is simply never constructed anymore.
    """


def run_alpha(
    alpha: AlphaDef,
    *,
    providers: list[DataProvider] | None = None,
    bundle: dict[str, pd.DataFrame] | None = None,
    ledger_root: Path,
    min_names: int = 5,
    _done: set[str] | None = None,
    **experiment_kwargs: Any,
) -> ExperimentResult | None:
    """Resolve the alpha's declared data, gate it, record the ledger row.

    Pass ``providers`` to resolve the declared data, or a pre-resolved ``bundle`` (the
    batch runner shares one bundle across alphas with the same requirements). Returns the
    :class:`~quant.experiment.harness.ExperimentResult`, or ``None`` when the alpha is
    already ledgered (idempotent skip), the data is insufficient, or the formula fails to
    evaluate.

    Internally ``finish_experiment(precompute_experiment(...))`` (qs-u201) — same two-stage
    composition ``run_experiment`` itself uses; a single call is byte-for-byte unchanged.
    """
    exp_id = alpha.content_id()
    if _done is None:
        try:
            _done = set(load_ledger(ledger_root).get("exp_id", []))
        except Exception:
            _done = set()
    if exp_id in _done:
        return None

    if bundle is None:
        if providers is None:
            raise ValueError("run_alpha needs either providers or a pre-resolved bundle")
        bundle = resolve_bundle(alpha.data_requirements, alpha.market, providers)

    stage_a_kwargs, stage_b_kwargs, _ = _split_stage_kwargs(
        {**experiment_kwargs, "min_names": min_names}
    )
    pre = _stage_a_precompute(alpha, bundle, min_names, stage_a_kwargs)
    if pre is None:
        return None
    return finish_experiment(pre, ledger_root=ledger_root, **stage_b_kwargs)


def _split_stage_kwargs(kwargs: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], int]:
    """Split ``run_alpha``/``run_queue``'s ``**experiment_kwargs`` at the qs-u201 seam.

    ``min_names`` is a ``run_alpha``-only guard (never forwarded to ``run_experiment`` at
    all); :data:`~quant.experiment.harness.STAGE_B_KWARGS` (``use_ledger_trials``/
    ``notify``) belong to :func:`~quant.experiment.harness.finish_experiment`; everything
    else is a :func:`~quant.experiment.harness.precompute_experiment` kwarg.
    """
    min_names = int(kwargs.get("min_names", 5))
    stage_b = {k: v for k, v in kwargs.items() if k in STAGE_B_KWARGS}
    stage_a = {k: v for k, v in kwargs.items() if k not in STAGE_B_KWARGS and k != "min_names"}
    return stage_a, stage_b, min_names


def _stage_a_precompute(
    alpha: AlphaDef,
    bundle: dict[str, pd.DataFrame],
    min_names: int,
    stage_a_kwargs: dict[str, Any],
) -> PrecomputedExperiment | None:
    """Stage A (qs-u201): resolve the alpha's factor → signal_fn, then run the
    embarrassingly-parallel half of ``run_experiment``. Mirrors ``run_alpha``'s exact skip
    conditions (insufficient data / bad formula / unresolvable jungle expr) but calls
    :func:`~quant.experiment.harness.precompute_experiment` instead of the full
    ``run_experiment`` — touches neither the ledger nor any other shared state, so it is
    safe to call from a worker process.
    """
    close = bundle.get("close")
    if close is None or close.empty or close.shape[1] < min_names:
        return None

    try:
        if alpha.source == "jungle" or alpha.extra.get("dialect") == "jungle":
            # Jungle DSL (Ma/Rank/…) is a different grammar from formulaic pandas
            # expressions — evaluate via the jungle seam, then the same panel_signal gate.
            from quant.alpha.jungle.dsl import AlphaJungleError, evaluate, with_vwap

            try:
                factor = evaluate(alpha.formula, with_vwap(bundle))
            except AlphaJungleError:
                return None
        else:
            factor = _factor_panel(alpha, bundle)
    except (FormulaError, ValueError, KeyError, TypeError):
        return None
    if factor is None:
        return None

    signal_fn = panel_signal(factor, frac=alpha.frac, long_short=alpha.long_short)
    return precompute_experiment(
        signal_fn,
        {"close": close},
        family=f"aq_{alpha.family or alpha.name}",
        lookback=alpha.horizon,
        holding=alpha.horizon,
        n_trials=alpha.n_trials,
        market=alpha.market,
        exp_id=alpha.content_id(),
        # qs-h5vb: the catalog keys this factor by spec.name, and zoo_alphas/library sources
        # set AlphaDef.name = spec.name — so alpha.name IS the catalog id. content_id() is the
        # market-specific experiment hash and is deliberately not used here.
        factor_ids=[alpha.name],
        **stage_a_kwargs,
    )


def _factor_panel(alpha: AlphaDef, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame | None:
    """Resolve an AlphaDef to a wide factor panel.

    Formulaic alphas go through :func:`compile_formula`. Zoo / library alphas carry
    ``extra["library"]=FactorSpec.name`` and are evaluated via :func:`compute_library`
    (one-spec) — same queue, no parallel API.
    """
    lib = alpha.extra.get("library")
    if lib:
        from quant.alpha.library import FactorSpec, compute_library, load_alpha101, load_alpha191

        # Prefer a process-local registry seeded by zoo_alphas / tests; fall back to full load.
        registry = get_library_registry()
        spec = registry.get(lib) if registry is not None else None
        if spec is None:
            pool = {**load_alpha101(), **load_alpha191()}
            spec = pool.get(lib)
        if spec is None or not isinstance(spec, FactorSpec):
            return None
        # Map open_ → open for ta_cn (providers emit open_; library expects open).
        lib_bundle = dict(bundle)
        if "open" not in lib_bundle and "open_" in lib_bundle:
            lib_bundle["open"] = lib_bundle["open_"]
        feats, skipped = compute_library({lib: spec}, lib_bundle)
        if lib in skipped:
            return None
        return feats[lib]
    return compile_formula(alpha.formula, names=tuple(bundle))(bundle)


# FactorSpec registry: quant.alpha.library.set_library_registry / get_library_registry


# process-local bundle cache: each worker resolves a (run_id, market, requirements) bundle
# once and reuses it across its tasks — avoids pickling a ~350MB panel from parent per task
# AND avoids re-fetching per task. loky reuses worker processes, so the global persists;
# run_id prevents a reused worker from serving a stale panel from a prior run_queue call.
_BUNDLE_CACHE: dict[tuple[str, str, tuple[str, ...]], dict[str, pd.DataFrame]] = {}


def _worker(
    alpha: AlphaDef,
    providers: list[DataProvider],
    kwargs: dict[str, Any],
    library_specs: dict[str, object] | None = None,
    run_id: str = "",
) -> PrecomputedExperiment | None:
    """Top-level (picklable) worker: STAGE A ONLY (qs-u201) — resolve bundle from the
    process-local cache, then :func:`_stage_a_precompute`. No ledger read or write happens
    in a worker process; the main process runs stage B (:func:`~quant.experiment.harness.
    finish_experiment`) serially, in queue order, after every worker call returns.

    ``library_specs`` re-seeds the FactorSpec registry in the child (loky does not inherit
    parent globals). ``run_id`` namespaces the bundle cache so loky-reused workers never
    serve a stale panel from a previous ``run_queue`` call (different providers / fixtures).
    """
    if library_specs is not None:
        set_library_registry(library_specs)
    key = (run_id, alpha.market, tuple(sorted(alpha.data_requirements)))
    bundle = _BUNDLE_CACHE.get(key)
    if bundle is None:
        bundle = resolve_bundle(alpha.data_requirements, alpha.market, providers)
        _BUNDLE_CACHE[key] = bundle
    stage_a_kwargs, _stage_b_kwargs, min_names = _split_stage_kwargs(kwargs)
    return _stage_a_precompute(alpha, bundle, min_names, stage_a_kwargs)


def run_queue(
    alphas: list[AlphaDef],
    *,
    providers: list[DataProvider],
    ledger_root: Path,
    n_jobs: int = 1,
    library_specs: dict[str, object] | None = None,
    **experiment_kwargs: Any,
) -> list[ExperimentResult]:
    """Run a batch of AlphaDefs through the data-agnostic runner.

    The whole batch is one search: every alpha's Deflated Sharpe is charged
    ``n_trials = len(alphas)`` (honest multiple testing — the batch pays as one
    campaign, not each alpha for itself). Idempotent (already-ledgered alphas skip).

    ``n_jobs > 1`` gates factors in parallel PROCESSES (run_experiment is CPU-bound —
    the GIL rules out threads). qs-u201: the parallel path runs each candidate's stage A
    (:func:`~quant.experiment.harness.precompute_experiment` — OOS returns + non-ledger
    gates) in the worker pool, in any order, then runs stage B
    (:func:`~quant.experiment.harness.finish_experiment` — the family_history charge, the
    DSR/net-gain gate, the ledger write) SERIALLY in the main process, ONE CANDIDATE AT A
    TIME, in the batch's declared order (``joblib.Parallel`` returns results in call order,
    not completion order, so this lines up automatically). That makes ``n_jobs>1``
    equivalent to ``n_jobs=1`` even when every alpha in the batch shares a ledger family —
    the family_history charge sees exactly the same prior siblings serial would have,
    regardless of which worker computed which candidate or in what order they finished.
    Each factor still writes its own ledger file, so the WRITE was always process-safe;
    what qs-u201 fixed was the CHARGE. Serial (``n_jobs == 1``) shares one process-local
    bundle cache; parallel resolves once per worker process.

    ``library_specs`` seeds the FactorSpec registry for zoo / ``extra["library"]`` alphas
    (required for hermetic subsets; full ta_cn load is the fallback when unset)."""
    import uuid
    from dataclasses import replace

    if library_specs is not None:
        set_library_registry(library_specs)

    try:
        done = set(load_ledger(ledger_root).get("exp_id", []))
    except Exception:
        done = set()
    n = len(alphas)
    pending = [
        replace(a, n_trials=max(n, a.n_trials)) for a in alphas if a.content_id() not in done
    ]
    if not pending:
        return []

    # Prefer explicit arg; else whatever zoo_alphas / set_library_registry seeded.
    specs = library_specs if library_specs is not None else get_library_registry()

    if n_jobs == 1:
        return _run_serial(pending, providers, ledger_root, done, experiment_kwargs)

    from joblib import Parallel, delayed

    run_id = uuid.uuid4().hex
    _BUNDLE_CACHE.clear()
    # Stage A: embarrassingly parallel, no ledger I/O. joblib.Parallel preserves the INPUT
    # order in its returned list regardless of which worker finished first, so `precomputed`
    # lines up 1:1 with `pending` — the property stage B's write-order guarantee depends on.
    precomputed = Parallel(n_jobs=n_jobs, backend="loky")(
        delayed(_worker)(a, providers, experiment_kwargs, specs, run_id) for a in pending
    )
    # Stage B: serial, in the main process, in QUEUE order — never completion order. This
    # is the actual qs-u201 fix: every candidate's cumulative-DSR charge sees exactly the
    # siblings before it in the batch, identically to n_jobs=1, no matter how many workers
    # ran stage A or in what order they happened to finish.
    _, stage_b_kwargs, _ = _split_stage_kwargs(experiment_kwargs)
    out: list[ExperimentResult] = []
    for pre in precomputed:
        if pre is None:
            continue
        out.append(finish_experiment(pre, ledger_root=ledger_root, **stage_b_kwargs))
    return out


def _run_serial(
    pending: list[AlphaDef],
    providers: list[DataProvider],
    ledger_root: Path,
    done: set[str],
    experiment_kwargs: dict[str, Any],
) -> list[ExperimentResult]:
    cache: dict[tuple[str, tuple[str, ...]], dict[str, pd.DataFrame]] = {}
    results: list[ExperimentResult] = []
    for alpha in pending:
        key = (alpha.market, tuple(sorted(alpha.data_requirements)))
        if key not in cache:
            cache[key] = resolve_bundle(alpha.data_requirements, alpha.market, providers)
        res = run_alpha(
            alpha, bundle=cache[key], ledger_root=ledger_root, _done=done, **experiment_kwargs
        )
        if res is not None:
            results.append(res)
            done.add(alpha.content_id())
    return results
