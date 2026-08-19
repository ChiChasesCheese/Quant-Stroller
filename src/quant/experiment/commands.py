"""``quant.experiment``'s CLI surface — ledger, gates, and the research loop (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else. The ``experiment`` / ``book`` toy commands that used to live here were
removed as zero-consumer surface (qs-6yyk.3).

:class:`ClickPhaseRunner` used to live in ``quant.cli`` for a structural reason: the
module-graph tiers spine is shell > research > signal > data, so the research tier may
not import the shell (import-linter, qs-gkh/#413). It can live here now because it no
longer *imports* the root group — ``register`` hands the group in, and the runner closes
over it. Same one-way dependency, expressed as a parameter instead of a file placement.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import click

if TYPE_CHECKING:
    from quant.experiment.research_loop import PhaseResult, ResearchLoop


@click.command("check-ledger-charges")
@click.option(
    "--root",
    "roots",
    multiple=True,
    help="Scratch/pod ledger dir to scan (repeatable). Default: every */ledger under research/.",
)
@click.option(
    "--pods",
    "pods_dir",
    default="research/pods",
    show_default=True,
    help="Pod directory to audit for verdicts the ledger cannot account for.",
)
def check_ledger_charges_cmd(roots: tuple[str, ...], pods_dir: str) -> None:
    """FAIL if a scratch/pod ledger holds searches the canonical history has never seen.

    ``promote_scratch`` is deliberately explicit — a sandbox sweep's rows never become shared
    history by accident. The hole is that FORGETTING it is silent: pod H's 45 searches lived only
    in a pod-local ledger, so the next run on that family read ``prior=0`` and got a
    normal-looking PASS standing on a bar that was too low. Over-charging is loud; under-charging
    is not. This turns the omission into a red build (qs-rl86).

    Scope caveat, stated because it decides where this is worth running: it can only see ledgers
    on the machine it runs on. Pods execute on fornax, so that is where it earns its keep — in
    cloud CI it sees only what is committed.
    """
    from quant.experiment.ledger import (
        LEGACY_UNCHARGED_PODS,
        load_ledger,
        pod_verdicts_without_ledger,
        readable_ledger,
        unpromoted_charges,
    )

    scan = [Path(r) for r in roots] or [p for p in Path("research").rglob("ledger") if p.is_dir()]
    found = unpromoted_charges(scan)

    # The second, more complete failure: a pod reached a verdict and NO ledger was ever written.
    # Only this half works in cloud CI — pod ledgers are gitignored and live on fornax, whereas
    # pod result JSONs are committed (qs-pfpf).
    pods = Path(pods_dir)
    gaps = (
        pod_verdicts_without_ledger(
            pods, load_ledger(readable_ledger()), allow=LEGACY_UNCHARGED_PODS
        )
        if pods.is_dir()
        else []
    )
    for g in gaps:
        click.echo(f"FAIL {g}")

    if not found and not gaps:
        click.echo(
            f"ok — {len(scan)} ledger root(s) scanned, every charge is in canonical; "
            f"{len(LEGACY_UNCHARGED_PODS)} pod(s) on the legacy allowlist"
        )
        return
    if not found:
        raise click.ClickException(f"{len(gaps)} pod verdict(s) the ledger cannot account for")
    by_family: dict[str, int] = {}
    for c in found:
        by_family[c.family] = by_family.get(c.family, 0) + c.n_trials
    for fam, trials in sorted(by_family.items(), key=lambda kv: -kv[1]):
        click.echo(f"FAIL {fam}: {trials} trials unpromoted")
    for c in found:
        click.echo(f"  {c}")
    raise click.ClickException(
        f"{len(found)} row(s) never reached the canonical history — future runs on these "
        f"families will be charged too little. Promote them: "
        f"python -c 'from quant.experiment.ledger import promote_scratch; promote_scratch(\"<dir>\")'"
    )


@click.command("scoreboard")
@click.option("--ledger", default="research/ledger", show_default=True, help="Ledger root dir")
def scoreboard_cmd(ledger: str) -> None:
    """Print the honest research scoreboard: best Sharpe per family, what gate blocked it,
    and how few of all the families tried cleared every gate (the multiple-testing reality)."""
    from quant.experiment.ledger import load_ledger, scoreboard

    # Display seam: printing most of the history beats printing none, and nobody is charged
    # for what a terminal renders. Dropped files are named on stderr (LedgerReadDegraded).
    df = load_ledger(Path(ledger), tolerate_unreadable=True)
    if df.empty:
        click.echo(f"No experiments in {ledger}")
        return
    sb = scoreboard(df)
    # 按策略栈层分段:三层的 PASS 语义不同(alpha=DSR vs 0 / overlay=vs 裸 benchmark /
    # book=组合质量),永不同榜——overlay 的 beta+风控 Sharpe 不再冒充最强 alpha。
    titles = {
        "alpha": "alpha(选股/择时信号)",
        "overlay": "overlay(风险/仓位覆盖 — PASS≠alpha,该比裸 benchmark)",
        "book": "book(组合层)",
    }
    for stack, grp in sb.groupby("stack", sort=False):
        click.echo(f"\n== {titles.get(str(stack), str(stack))} ==")
        click.echo(
            grp.drop(columns="stack").to_string(index=False, float_format=lambda x: f"{x:+.2f}")
        )
    n_pass = int((sb["verdict"] == "PASS").sum())
    click.echo(
        f"\n{int(sb['n_runs'].sum())} runs / {len(sb)} families -> "
        f"{n_pass} cleared all four gates ({n_pass / len(sb):.0%})."
    )


_DEFAULT_RESEARCH_LOOP_CKPT = Path("research/ops/research_loop.json")


class ClickPhaseRunner:
    """In-process ``quant`` CLI invoker — wraps existing click commands, no new judgment.

    Takes the root group as a constructor argument rather than importing it. That keeps
    the one-way dependency the module-graph tiers spine requires (shell > research >
    signal > data: the shell may import the research tier, never the reverse —
    import-linter contract, qs-gkh/#413) while letting the commands themselves live in
    the package that owns them (qs-e1nu.11).
    """

    def __init__(self, cli: click.Command) -> None:
        self._cli = cli

    def run(self, phase: str, argv: tuple[str, ...]) -> PhaseResult:
        from click.testing import CliRunner

        from quant.experiment.research_loop import PhaseResult

        result = CliRunner().invoke(self._cli, list(argv), catch_exceptions=True)
        code = 0 if result.exit_code is None else int(result.exit_code)
        meta: dict[str, object] = {"phase": phase}
        if result.exception is not None:
            meta["exception"] = repr(result.exception)
        return PhaseResult(exit_code=code, stdout=result.output or "", meta=meta)


@click.group("research-loop")
def research_loop_group() -> None:
    """研究状态机(checkpoint / HITL / 回放)——包现有 CLI,非 LangGraph 重写(qs-1yp.6)。

    漏斗:harvest → triage → propose → gate → promote → patrol。
    判决仍只走 ``run_experiment`` / ledger / ``promote``;本命令只编排与持久化。
    """


def _research_loop(checkpoint: Path) -> ResearchLoop:
    from quant.experiment.research_loop import CheckpointStore, ResearchLoop

    # The root group, taken from the live invocation rather than imported — see
    # ClickPhaseRunner's docstring for why the import direction matters.
    root = click.get_current_context().find_root().command
    return ResearchLoop(store=CheckpointStore(checkpoint), runner=ClickPhaseRunner(root))


@research_loop_group.command("status")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
@click.option("--json", "as_json", is_flag=True, help="Emit checkpoint JSON")
def research_loop_status(checkpoint: Path, as_json: bool) -> None:
    """Show durable research-loop phase + status."""
    import json as _json

    loop = _research_loop(checkpoint)
    ck = loop.checkpoint()
    if as_json:
        click.echo(_json.dumps(ck.to_dict(), indent=2, ensure_ascii=False))
        return
    click.echo(
        f"research-loop[{ck.run_id}]: phase={ck.phase} status={ck.status} events={len(ck.history)}"
    )


@research_loop_group.command("tick")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
def research_loop_tick(checkpoint: Path) -> None:
    """Run current phase once (CLI wrap or park at HITL)."""
    from quant.experiment.research_loop import HitlRequiredError

    loop = _research_loop(checkpoint)
    try:
        ck = loop.tick()
    except HitlRequiredError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"tick → phase={ck.phase} status={ck.status}")


@research_loop_group.command("approve")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
@click.option("--note", default="", help="HITL note (why approved / what ran externally)")
def research_loop_approve(checkpoint: Path, note: str) -> None:
    """HITL: approve current phase and advance."""
    from quant.experiment.research_loop import HitlRequiredError

    loop = _research_loop(checkpoint)
    try:
        ck = loop.approve(note=note)
    except HitlRequiredError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"approve → phase={ck.phase} status={ck.status}")


@research_loop_group.command("replay")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
@click.option("--json", "as_json", is_flag=True, help="Emit history JSON")
def research_loop_replay(checkpoint: Path, as_json: bool) -> None:
    """Replay append-only phase history from the checkpoint."""
    import json as _json
    from dataclasses import asdict

    loop = _research_loop(checkpoint)
    events = loop.replay()
    if as_json:
        click.echo(_json.dumps([asdict(e) for e in events], indent=2, ensure_ascii=False))
        return
    if not events:
        click.echo("(empty history)")
        return
    for e in events:
        extra = e.note or e.stdout[:60]
        click.echo(f"{e.ts}  {e.kind:12s}  {e.phase:8s}  exit={e.exit_code}  {extra}")


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(check_ledger_charges_cmd)
    cli.add_command(scoreboard_cmd)
    cli.add_command(research_loop_group)
