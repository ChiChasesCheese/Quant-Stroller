"""``quant.papertrack``'s CLI surface — decision replay + shadow diff (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import click

from quant.data.commands import parse_date


@click.command("replay-decisions")
@click.option(
    "--book", "book_name", required=True, help="a name in quant.papertrack.books.BOOK_REGISTRY"
)
@click.option(
    "--against",
    default=None,
    help='compare against "golden" (research/golden/decisions/<book>.jsonl, same panel window '
    "gen_golden_decisions.py used) or a path to a previously-written decision-sequence jsonl "
    "file (built from your own --start/--end -- the fingerprint check rejects a mismatch)",
)
@click.option(
    "--out", type=click.Path(path_type=Path), default=None, help="write the replayed sequence here"
)
@click.option(
    "--start",
    default=None,
    help="YYYY-MM-DD (default: full local baseline history); ignored with --against golden",
)
@click.option(
    "--end", default=None, help="YYYY-MM-DD (default: now); ignored with --against golden"
)
@click.option("--weight-atol", type=float, default=0.0, show_default=True)
def replay_decisions_cmd(
    book_name: str,
    against: str | None,
    out: Path | None,
    start: str | None,
    end: str | None,
    weight_atol: float,
) -> None:
    """Replay a registered book's decision sequence; diff it against a golden/file (qs-x8s7).

    This is the evidence tool the qs-jao4 / qs-wnok / qs-df69 execution-layer refactors are
    gated on: same BookSpec, same panel -> the decision sequence (timestamp, target weights)
    must match bit-for-bit. Returns are never compared -- two wrong executions can average to
    the same P&L, they cannot both replay to the same decisions by accident. Exits non-zero and
    prints the first divergence on any mismatch.
    """
    from quant.experiment.replay_decisions import PanelFingerprintMismatchError
    from quant.experiment.replay_decisions import diff_sequences as _diff_sequences
    from quant.experiment.replay_decisions import read_jsonl as _read_jsonl
    from quant.experiment.replay_decisions import replay_decisions as _replay_decisions
    from quant.experiment.replay_decisions import write_jsonl as _write_jsonl
    from quant.papertrack.books import BOOK_REGISTRY

    if book_name not in BOOK_REGISTRY:
        raise click.ClickException(
            f"unknown book {book_name!r} — registered: {sorted(BOOK_REGISTRY)}"
        )
    spec = BOOK_REGISTRY[book_name]()

    against_path: Path | None
    if against == "golden":
        from quant.papertrack.golden_decisions import golden_path, replay_for_golden

        fresh = replay_for_golden(book_name)
        against_path = golden_path(book_name)
    else:
        from quant.data.storage.csv_store import CsvBarStore
        from quant.papertrack.track import load_field_panels

        start_dt = parse_date(start) if start else datetime(2000, 1, 1, tzinfo=UTC)
        end_dt = parse_date(end) if end else datetime.now(UTC)
        panel = load_field_panels(spec, start_dt, end_dt, CsvBarStore())
        fresh = _replay_decisions(spec, panel)
        against_path = Path(against) if against else None

    if out is not None:
        _write_jsonl(fresh, out)
        click.echo(f"wrote {out} ({len(fresh.decisions)} decisions)")

    if against_path is None:
        click.echo(f"{book_name}: replayed {len(fresh.decisions)} decisions (no --against given)")
        return

    baseline = _read_jsonl(against_path)
    try:
        diff = _diff_sequences(baseline, fresh, weight_atol=weight_atol)
    except PanelFingerprintMismatchError as exc:
        raise click.ClickException(str(exc)) from exc

    if diff.ok:
        click.echo(f"{book_name}: matches {against_path} ({len(fresh.decisions)} decisions)")
        return
    click.echo(f"{book_name}: DIVERGED from {against_path} — {diff.kind.value}")
    click.echo(f"  {diff.detail}")
    if diff.first_divergence_moment is not None:
        click.echo(
            f"  first divergence: {diff.first_divergence_moment} / {diff.first_divergence_field}"
        )
        click.echo(f"  a (baseline): {diff.weights_a}")
        click.echo(f"  b (fresh):    {diff.weights_b}")
        click.echo(f"  max_abs_deviation: {diff.max_abs_deviation}")
    sys.exit(1)


@click.command("shadow-diff")
@click.option("--shadow", "shadow_path", required=True, type=click.Path(path_type=Path))
@click.option("--replay", "replay_path", required=True, type=click.Path(path_type=Path))
@click.option(
    "--weight-atol",
    type=float,
    default=1e-9,
    show_default=True,
    help="see quant.experiment.replay_decisions.diff_shadow_replay's docstring for why this "
    "default is non-zero, unlike replay-decisions' own --weight-atol",
)
def shadow_diff_cmd(shadow_path: Path, replay_path: Path, weight_atol: float) -> None:
    """Divergence-rate REPORT between a shadow-recorded decision sequence and an offline replay
    of the same book/window (qs-x7u0, the design spec's §4B).

    ``--shadow`` is a jsonl written by
    :class:`~quant.experiment.replay_decisions.DecisionRecorder` (see
    ``quant.papertrack.shadow.build_shadow_node``'s docstring for the manual runbook that
    produces one). ``--replay`` is a jsonl produced by ``quant replay-decisions --out`` covering
    (nominally) the same book and session.

    Unlike ``replay-decisions``, this command NEVER exits non-zero on a divergence and prints no
    "DIVERGED" verdict: a shadow run only proves consistency on the timepoints it happens to
    share with the replay (see the design spec's §5 "necessary, not sufficient" framing, and
    ``diff_shadow_replay``'s own docstring for the two concrete reasons the moment sets routinely
    differ even when nothing is wrong). The report is for a human to read, not a gate to pass.
    """
    from quant.experiment.replay_decisions import diff_shadow_replay, read_jsonl

    shadow = read_jsonl(shadow_path)
    replay = read_jsonl(replay_path)
    try:
        report = diff_shadow_replay(shadow, replay, weight_atol=weight_atol)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"{report.book}: shadow={shadow_path} replay={replay_path}")
    click.echo(
        f"  matched {report.matched} timepoints; {len(report.divergences)} diverged "
        f"({report.divergence_rate:.2%})"
    )
    click.echo(
        f"  only in shadow: {len(report.only_in_shadow)}; only in replay: "
        f"{len(report.only_in_replay)}"
    )
    for d in report.divergences:
        click.echo(f"  {d.moment_utc} / {d.mark_field}: max_abs_deviation={d.max_abs_deviation}")
        click.echo(f"    shadow: {d.shadow_weights}")
        click.echo(f"    replay: {d.replay_weights}")


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(replay_decisions_cmd)
    cli.add_command(shadow_diff_cmd)
