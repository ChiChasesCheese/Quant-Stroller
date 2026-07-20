"""Data-agnostic alpha test queue — consumes AlphaDefs, runs the standard gate.

The queue never knows how an alpha was authored, and an alpha never knows how its data is
fetched or how it's gated. ``run_alpha`` resolves the alpha's declared data via the
provider registry, compiles its formula against that bundle, and runs the standard
``run_experiment`` gauntlet (IC/purged-CV/DSR/cost/market-structure), recording to the
ledger. Idempotent by :meth:`AlphaDef.content_id` so re-submitting an identical alpha (or
re-running the queue) never double-counts. The counterpart to the coupled
``research/alpha_factory.py`` — same honest funnel, but design and test are decoupled.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from quant.alpha.formulaic import FormulaError, compile_formula
from quant.alpha.providers import DataProvider, resolve_bundle
from quant.alpha.spec import AlphaDef
from quant.experiment.harness import ExperimentResult, run_experiment
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import panel_signal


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
    :class:`ExperimentResult`, or ``None`` when the alpha is already ledgered (idempotent
    skip), the data is insufficient, or the formula fails to evaluate.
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
            factor = compile_formula(alpha.formula, names=tuple(bundle))(bundle)
    except (FormulaError, ValueError, KeyError, TypeError):
        return None

    signal_fn = panel_signal(factor, frac=alpha.frac, long_short=alpha.long_short)
    return run_experiment(
        signal_fn,
        {"close": close},
        family=f"aq_{alpha.family or alpha.name}",
        lookback=alpha.horizon,
        holding=alpha.horizon,
        n_trials=alpha.n_trials,
        ledger_root=ledger_root,
        market=alpha.market,
        exp_id=exp_id,
        **experiment_kwargs,
    )


# process-local bundle cache: each worker resolves a (market, requirements) bundle once
# and reuses it across its tasks — avoids pickling a ~350MB panel from parent per task
# AND avoids re-fetching per task. loky reuses worker processes, so the global persists.
_BUNDLE_CACHE: dict[tuple[str, tuple[str, ...]], dict[str, pd.DataFrame]] = {}


def _worker(
    alpha: AlphaDef, providers: list[DataProvider], ledger_root: Path, kwargs: dict[str, Any]
) -> ExperimentResult | None:
    """Top-level (picklable) worker: resolve bundle from the process-local cache, run.

    Process-safe by construction — each alpha writes its OWN ``<content_id>.parquet``
    ledger row (no shared file), so concurrent workers never collide."""
    key = (alpha.market, tuple(sorted(alpha.data_requirements)))
    bundle = _BUNDLE_CACHE.get(key)
    if bundle is None:
        bundle = resolve_bundle(alpha.data_requirements, alpha.market, providers)
        _BUNDLE_CACHE[key] = bundle
    return run_alpha(alpha, bundle=bundle, ledger_root=ledger_root, _done=set(), **kwargs)


def run_queue(
    alphas: list[AlphaDef],
    *,
    providers: list[DataProvider],
    ledger_root: Path,
    n_jobs: int = 1,
    **experiment_kwargs: Any,
) -> list[ExperimentResult]:
    """Run a batch of AlphaDefs through the data-agnostic runner.

    The whole batch is one search: every alpha's Deflated Sharpe is charged
    ``n_trials = len(alphas)`` (honest multiple testing — the batch pays as one
    campaign, not each alpha for itself). Idempotent (already-ledgered alphas skip).

    ``n_jobs > 1`` gates factors in parallel PROCESSES (run_experiment is CPU-bound —
    the GIL rules out threads). Safe because each factor writes its own ledger file and
    parallelism is an execution detail, never a result change (pinned by test). Serial
    (``n_jobs == 1``) shares one process-local bundle cache; parallel resolves once per
    worker process."""
    from dataclasses import replace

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

    if n_jobs == 1:
        return _run_serial(pending, providers, ledger_root, done, experiment_kwargs)

    from joblib import Parallel, delayed

    _BUNDLE_CACHE.clear()
    out = Parallel(n_jobs=n_jobs, backend="loky")(
        delayed(_worker)(a, providers, ledger_root, experiment_kwargs) for a in pending
    )
    return [r for r in out if r is not None]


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
