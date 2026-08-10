"""``quant.review``'s CLI surface — the Cloud Review Loop entries (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

from pathlib import Path

import click


@click.command("review-sync")
@click.option("--pr", type=int, required=True, help="Pull request number")
@click.option("--repo", default=None, help="owner/name (default: gh remote)")
@click.option(
    "--inbox-root",
    type=click.Path(path_type=Path),
    default=None,
    help="inbox dir (default: .review_inbox/)",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON for agent consumption")
@click.option(
    "--strict",
    is_flag=True,
    help="exit 1 when open findings remain (default: 0 — Bugbot must not block agents)",
)
def review_sync_cmd(
    pr: int, repo: str | None, inbox_root: Path | None, as_json: bool, strict: bool
) -> None:
    """Pull Bugbot/human/CI review activity into the cross-agent inbox + action plan.

    Closes the ``subscribe_pr_activity`` gap: any coding agent (Cursor Cloud,
    Claude Code, fornax) can re-sync the same PR and continue fixing.
    Merge policy: repo CI only — Bugbot is advisory.
    """
    from quant.review.__main__ import main as review_main

    argv = ["sync", "--pr", str(pr)]
    if repo:
        argv.extend(["--repo", repo])
    if inbox_root is not None:
        argv.extend(["--inbox-root", str(inbox_root)])
    if as_json:
        argv.append("--json")
    if strict:
        argv.append("--strict")
    raise SystemExit(review_main(argv))


@click.command("review-inbox")
@click.option("--pr", type=int, required=True)
@click.option("--inbox-root", type=click.Path(path_type=Path), default=None)
@click.option("--json", "as_json", is_flag=True)
def review_inbox_cmd(pr: int, inbox_root: Path | None, as_json: bool) -> None:
    """Read the persisted review inbox for a PR (cross-platform agent handoff)."""
    from quant.review.__main__ import main as review_main

    argv = ["inbox", "--pr", str(pr)]
    if inbox_root is not None:
        argv.extend(["--inbox-root", str(inbox_root)])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@click.command("review-rubric")
@click.option(
    "--changed-file",
    "changed",
    multiple=True,
    help="path relative to repo root (repeatable)",
)
@click.option("--root", type=click.Path(path_type=Path), default=Path("."))
@click.option("--pr", type=int, default=0)
@click.option("--json", "as_json", is_flag=True)
def review_rubric_cmd(changed: tuple[str, ...], root: Path, pr: int, as_json: bool) -> None:
    """Local structural rubric for new modules (design/tests/docs/changelog/coupling)."""
    from quant.review.__main__ import main as review_main

    argv = ["rubric", "--root", str(root), "--pr", str(pr)]
    for path in changed:
        argv.extend(["--changed-file", path])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@click.command("review-merge-gate")
@click.option("--pr", type=int, required=True)
@click.option("--repo", default=None, help="owner/name (default: gh remote)")
@click.option("--json", "as_json", is_flag=True)
def review_merge_gate_cmd(pr: int, repo: str | None, as_json: bool) -> None:
    """Repo-CI merge gate — ignores Cursor Bugbot (usage limits must never block merge)."""
    from quant.review.__main__ import main as review_main

    argv = ["merge-gate", "--pr", str(pr)]
    if repo:
        argv.extend(["--repo", repo])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@click.command("review-check-guard")
@click.option("--pr", type=int, required=True)
@click.option("--repo", default=None, help="owner/name (default: gh remote)")
@click.option(
    "--check",
    "expected",
    multiple=True,
    help='expected check-run name (repeatable; default "lint · type · test")',
)
@click.option("--timeout-minutes", type=float, default=10.0, show_default=True)
@click.option("--poll-seconds", type=float, default=20.0, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def review_check_guard_cmd(
    pr: int,
    repo: str | None,
    expected: tuple[str, ...],
    timeout_minutes: float,
    poll_seconds: float,
    as_json: bool,
) -> None:
    """Alert if the expected check-suite never appears within a timeout (qs-cdk7).

    Distinguishes never-dispatched (real CI-infra alert, exit 1) from still-pending
    (exit 0) from conflicting/dirty (exit 2, rebase first) — see
    ``quant.review.check_guard``. "CI was never scheduled" looks identical to "CI
    hasn't started yet" in the GitHub UI; this closes that gap.
    """
    from quant.review.__main__ import main as review_main

    argv = ["check-guard", "--pr", str(pr)]
    if repo:
        argv.extend(["--repo", repo])
    for name in expected:
        argv.extend(["--check", name])
    argv.extend(["--timeout-minutes", str(timeout_minutes)])
    argv.extend(["--poll-seconds", str(poll_seconds)])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(review_sync_cmd)
    cli.add_command(review_inbox_cmd)
    cli.add_command(review_rubric_cmd)
    cli.add_command(review_merge_gate_cmd)
    cli.add_command(review_check_guard_cmd)
