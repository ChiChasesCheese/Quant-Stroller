"""Jungle autoloop cron entry — propose → run_queue → mutate (qs-1yp.4 / G2.2).

Run directly::

    uv run python -m quant.scheduler.flows.jungle_autoloop --dry-run

Or deploy via Prefect (observability only — gate logic stays in
:func:`~quant.experiment.jungle_autoloop.run_autoloop`, not a parallel API)::

    prefect deployment run jungle-autoloop

``qs-1xb`` (zoo battery + Prefect n_jobs) and ``qs-g6c`` (RD-Agent) remain separate.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from quant.alpha.jungle.proposer import MutationProposer
from quant.alpha.providers import OHLCVProvider
from quant.experiment.jungle_autoloop import AutoloopConfig, AutoloopReport, run_autoloop

DEFAULT_LEDGER = Path("research/ledger/jungle_autoloop")


def default_providers(market: str, *, start: str = "2010-01-01") -> list[Any]:
    """OHLCV-only providers for the autoloop smoke path (cross-modal is out of scope)."""
    _ = market  # reserved for future CN universe / cross-modal wiring
    return [OHLCVProvider(start=start)]


def jungle_autoloop_flow(
    *,
    market: str = "us.stock",
    batch_size: int = 3,
    seed: int = 0,
    dry_run: bool = False,
    ledger_root: Path | str = DEFAULT_LEDGER,
    providers: list[Any] | None = None,
    n_jobs: int = 1,
) -> AutoloopReport:
    """One unattended jungle round for cron / Prefect.

    ``n_jobs`` is handed straight to :func:`~quant.experiment.alpha_queue.run_queue`
    (loky processes, default serial) — an execution knob on the ONE queue seam, never a
    second gate path. Each alpha still writes its own ``<content_id>.parquet`` ledger row.
    """
    root = Path(ledger_root)
    root.mkdir(parents=True, exist_ok=True)
    report = run_autoloop(
        providers=providers if providers is not None else default_providers(market),
        ledger_root=root,
        proposer=MutationProposer(seed=seed),
        config=AutoloopConfig(market=market, batch_size=batch_size, seed=seed),
        dry_run=dry_run,
        n_jobs=n_jobs,
    )
    logger.info(report.summary_line())
    return report


try:  # optional — hermetic hosts may lack Prefect scheduler extras
    from prefect import flow as _prefect_flow

    jungle_autoloop_flow = _prefect_flow(name="jungle-autoloop")(jungle_autoloop_flow)
except ImportError:  # pragma: no cover
    pass


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="us.stock")
    ap.add_argument("--batch-size", type=int, default=3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--ledger-root", type=Path, default=DEFAULT_LEDGER)
    ap.add_argument("--n-jobs", type=int, default=1, help="loky processes for run_queue")
    args = ap.parse_args(argv)
    jungle_autoloop_flow(
        market=args.market,
        batch_size=args.batch_size,
        seed=args.seed,
        dry_run=args.dry_run,
        ledger_root=args.ledger_root,
        n_jobs=args.n_jobs,
    )


if __name__ == "__main__":
    main()
