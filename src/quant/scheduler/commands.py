"""``quant.scheduler``'s CLI surface — the jungle autoloop cron entry (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

from pathlib import Path

import click


@click.command("jungle-autoloop")
@click.option("--market", default="us.stock", show_default=True)
@click.option("--batch-size", default=3, show_default=True, type=int)
@click.option("--seed", default=0, show_default=True, type=int)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Plan propose+mutate waves without calling run_queue / writing ledger",
)
@click.option(
    "--ledger-root",
    type=click.Path(path_type=Path),
    default=None,
    help="Ledger root (default research/ledger/jungle_autoloop)",
)
@click.option(
    "--n-jobs",
    default=1,
    show_default=True,
    type=int,
    help=(
        "loky processes for run_queue (1 = serial). Safe even though the autoloop stamps ONE "
        "family on the whole campaign: run_queue runs the ledger charge/write serially, in "
        "queue order, in the main process regardless of --n-jobs (qs-u201)"
    ),
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (for agent / cron)")
def jungle_autoloop_cmd(
    market: str,
    batch_size: int,
    seed: int,
    dry_run: bool,
    ledger_root: Path | None,
    n_jobs: int,
    as_json: bool,
) -> None:
    """Jungle cron 入口:proposer → run_queue → ledger → 失败变异再提(一轮无人值守)。

    不绕过闸门;n_trials = 本轮 campaign 规模。``--dry-run`` 只规划不落账。
    ``--n-jobs`` 是 ``run_queue`` 的执行档位(loky 进程),不改判决路径——本环把整轮候选压在
    同一个 family 下,但 run_queue 的账本计费段(family_history 读账+DSR 闸+落账)永远串行、
    按队列序在主进程执行,与 --n-jobs 无关,所以并行不会少计累计 DSR(qs-u201 根修)。
    Related: qs-1xb (zoo Prefect) / qs-g6c (RD-Agent) — 不在本命令范围。
    """
    import json as _json

    from loguru import logger

    from quant.alpha.jungle.proposer import MutationProposer
    from quant.experiment.alpha_queue import SameFamilyParallelError
    from quant.experiment.jungle_autoloop import (
        DEFAULT_LEDGER,
        AutoloopConfig,
        default_providers,
        run_autoloop,
    )

    root = ledger_root or DEFAULT_LEDGER
    root.mkdir(parents=True, exist_ok=True)
    try:
        report = run_autoloop(
            providers=default_providers(market),
            ledger_root=root,
            proposer=MutationProposer(seed=seed),
            config=AutoloopConfig(market=market, batch_size=batch_size, seed=seed),
            dry_run=dry_run,
            n_jobs=n_jobs,
        )
    except SameFamilyParallelError as exc:
        # qs-u201: never raised by run_queue anymore (the real fix removed the reason this
        # existed) — kept as defensive rendering only, so IF anything ever raises this
        # specific type again it surfaces as a clean CLI error, not a traceback.
        raise click.ClickException(str(exc)) from exc
    logger.info(report.summary_line())
    if as_json:
        click.echo(
            _json.dumps(
                {
                    "dry_run": report.dry_run,
                    "n_trials": report.n_trials,
                    "n_proposed": len(report.proposed),
                    "n_gated": len(report.gated),
                    "n_mutated": len(report.mutated),
                    "n_re_gated": len(report.re_gated),
                    "summary": report.summary_line(),
                    "formulas_proposed": [a.formula for a in report.proposed],
                    "formulas_mutated": [a.formula for a in report.mutated],
                },
                ensure_ascii=False,
            )
        )
        return
    click.echo(report.summary_line())
    for a in report.proposed:
        click.echo(f"  propose: {a.formula}")
    for a in report.mutated:
        click.echo(f"  mutate:  {a.formula}")
    for r in (*report.gated, *report.re_gated):
        click.echo(f"  gate:    {r.exp_id} {r.verdict} sharpe={r.sharpe:.3f}")


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(jungle_autoloop_cmd)
