"""Hooks must follow **the worktree being operated on**, not any one checkout (qs-indz).

`core.hooksPath` is **repo-level** config shared by every worktree. When it is stored as an
**absolute path** -- measured to be exactly how the primary checkout is configured -- each
worktree agent's push runs the hooks from **whatever commit the primary checkout is sitting on**,
and the primary checkout is rarely on main (it is the human's working copy).

Net effect: the earliest interception point of ADR-0012 is dead for every worktree worker. The
cost was measured twice: the supervisor filed qs-zn6a (a P1 bug) without a probe and **pushed
with a fully green local pre-push**; qs-e1nu.34/.35 likewise, with red appearing only in CI and
thereby blocking five concurrent PRs. fornax's self-hosted runners number only 4 and often
queue -- a gate is worth most when it rings **early**, and this one had been moved to the
latest possible position.

**What is tested here, and why this way**: when qs-indz was filed it said "no honest red probe
can be written", because what is broken is the **install method** (configuration on the
operator's machine), and an assertion against it would be environment-dependent and degrade to
a skip -- exactly the shape `test_every_probe_in_the_repo_is_free_of_silent_skips` forbids.

That reasoning holds for a **probe**, not for **this**: instead of asking "is this machine
configured correctly", the tests **build a repo + a worktree** in `tmp_path`, reproduce the bad
shape of an absolute `core.hooksPath`, and then assert that the repo's dispatcher rescues it.
The criterion is therefore a property of **the repo's own code**, not of some machine's state --
zero skips, same verdict on any machine.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOKS = REPO / ".githooks"
HOOK_NAMES = ("pre-commit", "pre-push")


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=60
    )


@pytest.fixture
def two_worktrees(tmp_path: Path) -> tuple[Path, Path]:
    """A primary checkout + a worktree (+ a bare remote so pre-push has somewhere to push),
    each with its own `.githooks` whose contents deliberately differ.

    The primary tree's copy is written as "stale" and the worktree's as "fresh" -- so which tree
    the hook was actually read from is a directly readable fact, not something to infer.
    """
    main, wt, remote = tmp_path / "main", tmp_path / "wt", tmp_path / "remote.git"
    main.mkdir()
    _git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    _git("init", "-q", "-b", "main", cwd=main)
    _git("config", "user.email", "t@example.invalid", cwd=main)
    _git("config", "user.name", "t", cwd=main)
    _git("remote", "add", "origin", str(remote), cwd=main)
    (main / ".githooks" / "hooks.d").mkdir(parents=True)
    (main / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=main)
    _git("commit", "-q", "--no-verify", "-m", "seed", cwd=main)
    _git("worktree", "add", "-q", str(wt), "-b", "wt", cwd=main)
    (wt / ".githooks" / "hooks.d").mkdir(parents=True)
    return main, wt


def _drive(hook: str, wt: Path) -> subprocess.CompletedProcess[str]:
    """Do the operation that fires ``hook`` in the worktree, and return git's own result.

    Driving each hook through the real git command is the point: what is under test is git's
    *resolution* of ``core.hooksPath``, so calling the script directly would test nothing.
    """
    (wt / "f.txt").write_text("x\n")
    _git("add", "-A", cwd=wt)
    if hook == "pre-commit":
        return subprocess.run(
            ["git", "commit", "-m", "x"], cwd=wt, capture_output=True, text=True, timeout=60
        )
    _git("commit", "-q", "--no-verify", "-m", "x", cwd=wt)
    return subprocess.run(
        ["git", "push", "-q", "origin", "wt"], cwd=wt, capture_output=True, text=True, timeout=60
    )


def _install(tree: Path, name: str, tag: str) -> None:
    """Install the repo's real dispatcher into `tree`, with a hook body that reports its own
    identity."""
    shutil.copy(HOOKS / name, tree / ".githooks" / name)
    (tree / ".githooks" / name).chmod(0o755)
    body = tree / ".githooks" / "hooks.d" / name
    body.write_text(f'#!/bin/sh\necho "BODY={tag}"\nexit 1\n')
    body.chmod(0o755)


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_an_absolute_hookspath_still_runs_the_worktrees_own_hook(
    name: str, two_worktrees: tuple[Path, Path]
) -> None:
    """Core contract: even when `core.hooksPath` is pinned to the primary checkout's absolute
    path, operations in the worktree still run **the worktree's own** hook body. This is the
    bad shape of qs-indz."""
    main, wt = two_worktrees
    _install(main, name, "STALE-MAIN-CHECKOUT")
    _install(wt, name, "FRESH-WORKTREE")
    _git("config", "core.hooksPath", str(main / ".githooks"), cwd=main)

    out = _drive(name, wt)

    assert "BODY=FRESH-WORKTREE" in out.stderr + out.stdout, out.stderr + out.stdout
    assert "BODY=STALE-MAIN-CHECKOUT" not in out.stderr + out.stdout


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_a_relative_hookspath_needs_no_redirect_positive_control(
    name: str, two_worktrees: tuple[Path, Path]
) -> None:
    """Positive control one: a relative `core.hooksPath` already resolves per worktree, so the
    dispatcher should not interfere.

    Measured (qs-indz re-check): the relative value `.githooks` resolves to the worktree's own
    copy inside a worktree, and only the absolute value pins to the primary tree -- so the
    one-line fix for the operator is **to make it relative**, and this dispatcher layer is the
    backstop for configuration on other people's machines that we cannot change.
    """
    main, wt = two_worktrees
    _install(main, name, "STALE-MAIN-CHECKOUT")
    _install(wt, name, "FRESH-WORKTREE")
    _git("config", "core.hooksPath", ".githooks", cwd=main)

    out = _drive(name, wt)

    assert "BODY=FRESH-WORKTREE" in out.stderr + out.stdout
    assert "钩子体取自本工作树" not in out.stderr  # no redirect needed, hence no noise


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_the_hook_body_really_can_block_the_operation_positive_control(
    name: str, two_worktrees: tuple[Path, Path]
) -> None:
    """Positive control two: this chain **really** can block an operation.

    Without it, the two tests above might just be comparing two echoes, when what must be
    guaranteed is that "the hook body's non-zero exit code passes through the dispatcher" -- a
    shim that swallows the exit code silently disables every gate, the very shape this ticket
    set out to eliminate.
    """
    main, wt = two_worktrees
    _install(main, name, "STALE-MAIN-CHECKOUT")
    _install(wt, name, "FRESH-WORKTREE")
    _git("config", "core.hooksPath", str(main / ".githooks"), cwd=main)

    out = _drive(name, wt)

    assert out.returncode != 0, (
        "hook body exit 1 did not block the commit -- the dispatcher swallowed the exit code"
    )


@pytest.mark.parametrize("name", HOOK_NAMES)
def test_the_shipped_dispatcher_is_executable_and_delegates(name: str) -> None:
    """The two dispatchers shipped in the repo must be executable and really point at hooks.d.

    git **silently skips** a non-executable hook -- the same shape as "the gate is green but
    guards nothing"."""
    shim = HOOKS / name
    body = HOOKS / "hooks.d" / name

    assert shim.is_file() and shim.stat().st_mode & 0o111, f"{shim} is not executable"
    assert body.is_file() and body.stat().st_mode & 0o111, f"{body} is not executable"
    assert f"hooks.d/{name}" in shim.read_text(encoding="utf-8")
    assert "rev-parse --show-toplevel" in shim.read_text(encoding="utf-8")


def test_the_probe_gate_is_still_in_the_pre_push_body() -> None:
    """The original symptom of qs-indz was the probes line **missing** from pre-push. Pin that it is
    still there."""
    body = (HOOKS / "hooks.d" / "pre-push").read_text(encoding="utf-8")

    assert "quant.probes" in body
