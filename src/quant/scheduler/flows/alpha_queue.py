"""Alpha-queue Prefect flow — observable wrap over ``run_queue`` (qs-1xb).

Replaces bare tmux loops for zoo / source batteries: retries, concurrency visibility,
and the same ``n_jobs`` process-parallel gate already on ``run_queue``.

Run directly::

    uv run python -m quant.scheduler.flows.alpha_queue

Or deploy via Prefect and pass alphas/providers from a deployment parameter factory
(see ``research/alpha_queue_run.py --prefect``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from prefect import flow

from quant.alpha.providers import DataProvider
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import run_queue
from quant.experiment.harness import ExperimentResult


@flow(name="alpha-queue")
def alpha_queue_flow(
    alphas: list[AlphaDef],
    *,
    providers: list[DataProvider],
    ledger_root: Path,
    n_jobs: int = 1,
    library_specs: dict[str, object] | None = None,
    **experiment_kwargs: Any,
) -> list[ExperimentResult]:
    """Prefect entry: delegate to :func:`run_queue` (bit-identical to the bare call)."""
    return run_queue(
        alphas,
        providers=providers,
        ledger_root=ledger_root,
        n_jobs=n_jobs,
        library_specs=library_specs,
        **experiment_kwargs,
    )


if __name__ == "__main__":  # pragma: no cover - CLI smoke
    raise SystemExit(
        "Wire alphas via research/alpha_queue_run.py --prefect "
        "(this module is the flow definition, not a standalone battery)."
    )
