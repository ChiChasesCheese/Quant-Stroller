"""``quant.experiment``'s CLI surface — ledger, gates, and the research loop (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.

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

from quant.data.commands import load_us_stock_panels

if TYPE_CHECKING:
    import pandas as pd

    from quant.experiment.research_loop import PhaseResult, ResearchLoop

# The "1" in the 12-1 momentum: skip the most recent month so the formation
# return excludes the short-term reversal window.
_MOM_SKIP = 21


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
@click.option(
    "--ledger",
    default=None,
    help=(
        "Ledger root dir  [default: the canonical ledger ($QUANT_LEDGER), else the git "
        "snapshot, else the pre-ADR-0009 in-repo directory]"
    ),
)
def scoreboard_cmd(ledger: str | None) -> None:
    """Print the honest research scoreboard: best Sharpe per family, what gate blocked it,
    and how few of all the families tried cleared every gate (the multiple-testing reality).

    With no --ledger this reads whichever ledger this machine actually has.
    """
    from quant.experiment.ledger import LedgerRoot, load_ledger, readable_ledger, scoreboard

    # qs-e1nu.9 — the default is a SEAM, not a path. It used to be the literal
    # "research/ledger", a directory ADR-0009 moved OUT of the worktree, so a clean checkout has
    # none and this command answered "No experiments" on machines whose ledger was full, while
    # GET /api/reports/scoreboard — already on readable_ledger() — reported the real families off
    # the same data. Two interfaces, one fact, two answers. One seam, three grounds, in order:
    # canonical ($QUANT_LEDGER) -> git snapshot (the cloud case: CI and the docs build have a repo
    # but no ~/) -> the pre-migration in-repo directory. An explicit --ledger still wins.
    root = Path(ledger) if ledger else readable_ledger()
    # Display seam: printing most of the history beats printing none, and nobody is charged
    # for what a terminal renders. Dropped files are named on stderr (LedgerReadDegraded).
    df = load_ledger(root, tolerate_unreadable=True)
    if df.empty:
        click.echo(f"No experiments in {ledger or LedgerRoot.coerce(root).path}")
        return
    sb = scoreboard(df)
    # Segment by strategy-stack layer: the PASS semantics differ across the three layers
    # (alpha = DSR vs 0 / overlay = vs bare benchmark / book = portfolio quality), so they never
    # share a leaderboard -- an overlay's beta + risk-control Sharpe no longer poses as the
    # best alpha.
    titles = {
        "alpha": "alpha (stock-selection / timing signals)",
        "overlay": "overlay (risk / position overlay; PASS != alpha, compare to bare benchmark)",
        "book": "book (portfolio layer)",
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


@click.command("experiment")
@click.option("--lookback", default=252, show_default=True, help="Momentum formation window (bars)")
@click.option(
    "--holding", default=21, show_default=True, help="Holding period (bars); sets embargo"
)
@click.option(
    "--top-frac", default=0.25, show_default=True, help="Long the top fraction by momentum"
)
def experiment(lookback: int, holding: int, top_frac: float) -> None:
    """Run a 12-1 cross-sectional momentum signal through the experiment chokepoint.

    Loads the us.stock baseline from the local vendor cache (no network), builds a causal
    long-only top-fraction momentum book, runs it through ``run_experiment`` (gates +
    purged/embargo OOS), and prints the freqtrade-style report.
    """
    import tempfile

    import numpy as np

    from quant.backtest.report import format_report
    from quant.experiment.harness import run_experiment

    panels = load_us_stock_panels()
    close = panels["close"]
    # Keep the skip strictly inside the formation window for tiny lookbacks.
    skip = min(_MOM_SKIP, max(int(lookback) - 1, 1))

    def signal_fn(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]
        mom = c.shift(skip) / c.shift(int(lookback)) - 1.0  # causal 12-1 formation return
        rank = mom.rank(axis=1, ascending=False)
        k = (mom.notna().sum(axis=1) * top_frac).round().clip(lower=1)
        sel = rank.le(k, axis=0).astype(float)
        return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    ledger_root = Path(tempfile.mkdtemp(prefix="quant_experiment_"))
    result = run_experiment(
        signal_fn,
        {"close": close},
        family="cli_momentum",
        lookback=int(lookback),
        holding=int(holding),
        n_trials=1,
        ledger_root=ledger_root,
    )
    click.echo(format_report(result))


@click.command("book")
@click.option("--window", default=252, show_default=True, help="Trailing window for allocation")
@click.option(
    "--max-weight", default=0.5, show_default=True, help="Per-pod capital concentration cap"
)
@click.option("--ledger", default=None, help="Optional ledger root to record the book's verdict")
def book(window: int, max_weight: float, ledger: str | None) -> None:
    """Run a Citadel-style pod book on the local us.stock baseline cache (no network).

    Builds three causal sleeves (low-vol / momentum / reversal) from the us.stock close panel,
    market-neutralizes each (``beta_hedge`` vs the equal-weight market), allocates them into a
    book (two-tier risk + dynamic + de-correlated + concentration-capped capital), and gates the
    combined book (deflated-Sharpe + diversification). Prints the verdict and each gate.
    """
    from quant.experiment import gate_book
    from quant.portfolio import beta_hedge

    close = load_us_stock_panels()["close"]
    rets = close.pct_change(fill_method=None)
    market = rets.mean(axis=1)  # equal-weight market proxy to neutralize against

    def _sleeve(weights: pd.DataFrame) -> pd.Series:
        w = weights.div(weights.abs().sum(axis=1), axis=0).fillna(0.0)
        return (w.shift(1) * rets).sum(axis=1, min_count=1)

    inv_vol = 1.0 / rets.rolling(63, min_periods=63).std()
    mom = (close.shift(21) / close.shift(252) - 1.0).rank(axis=1, pct=True)
    rev = (-rets.rolling(5, min_periods=5).sum()).rank(axis=1, pct=True)
    raw = {
        "low_vol": _sleeve(inv_vol),
        "momentum": _sleeve((mom >= 0.5).astype(float)),
        "reversal": _sleeve((rev >= 0.5).astype(float)),
    }
    hedged = {k: beta_hedge(v, market, window=252) for k, v in raw.items()}
    res = gate_book(
        hedged,
        n_trials=3,
        window=int(window),
        decorrelate=True,
        max_weight=float(max_weight),
        family="cli_book",
        ledger_root=Path(ledger) if ledger else None,
    )
    click.echo(
        f"BOOK verdict: {res.verdict}  (Sharpe {res.sharpe:+.2f}, "
        f"div_ratio {res.detail['div_ratio']:.2f})"
    )
    for g in res.gates:
        click.echo(f"  gate {g.name:16s}: {g.severity.value:4s} - {g.message}")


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
    """Research state machine (checkpoint / HITL / replay), wrapping the existing CLI.

    Not a LangGraph rewrite (qs-1yp.6). Funnel: harvest -> triage -> propose -> gate -> promote
    -> patrol. Verdicts still go only through ``run_experiment`` / ledger / ``promote``; this
    command only orchestrates and persists.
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
    cli.add_command(experiment)
    cli.add_command(book)
    cli.add_command(research_loop_group)
