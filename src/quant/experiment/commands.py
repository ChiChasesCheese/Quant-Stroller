"""``quant.experiment``'s CLI surface — the ledger commands (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else. The research-loop group and the ``experiment`` / ``book`` toy commands that
used to live here were removed as zero-consumer surface (qs-6yyk.3).
"""

from __future__ import annotations

from pathlib import Path

import click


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


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(check_ledger_charges_cmd)
    cli.add_command(scoreboard_cmd)
