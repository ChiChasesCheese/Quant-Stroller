"""Shared beads (``bd``) CLI helpers — actor attribution + binary resolve.

Scout / review / future agent paths share this so ``created_by`` is stable and
``review`` does not import ``scout``. See ``docs/agents/issue-tracker.md``.

qs-6yyk.4: stdlib-only on purpose (dropped ``loguru``) — ``quant.review.coord``
imports this directly, and ``tests/review/test_review_module.py`` allowlists
only stdlib + ``quant.review.*`` top-level imports for the package.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import warnings
from pathlib import Path


def resolve_bd_actor(*, default: str | None = None) -> str | None:
    """Resolve beads audit actor for ``bd --actor``.

    Priority: ``BEADS_ACTOR`` → deprecated ``BD_ACTOR`` → ``default``.
    Empty env value means "no actor flag" (fall through to bd's git/$USER chain).
    """
    for key in ("BEADS_ACTOR", "BD_ACTOR"):
        value = os.environ.get(key)
        if value is not None:
            trimmed = value.strip()
            return trimmed or None
    if default is None:
        return None
    trimmed_default = default.strip()
    return trimmed_default or None


def bd_executable() -> str | None:
    """Resolve bd in cloud-friendly order: BD_BIN, PATH, then ~/.local/bin/bd."""
    configured = os.environ.get("BD_BIN")
    if configured:
        found = shutil.which(configured)
        if found is not None:
            return found
        configured_path = Path(configured).expanduser()
        if configured_path.exists() and os.access(configured_path, os.X_OK):
            return str(configured_path)
        warnings.warn(
            f"bd_cli: BD_BIN={configured!r} does not exist or is not executable; "
            "falling back to PATH/~/.local/bin resolution",
            stacklevel=2,
        )
    found = shutil.which("bd")
    if found is not None:
        return found
    home_bin = Path.home() / ".local" / "bin" / "bd"
    if home_bin.exists():
        return str(home_bin)
    return None


def run_bd(args: list[str], *, actor: str | None = None) -> str:
    """Run ``bd`` with optional ``--actor`` for stable ``created_by`` attribution."""
    bd = bd_executable() or "bd"
    resolved = resolve_bd_actor(default=actor)
    cmd = [bd]
    if resolved:
        cmd.extend(["--actor", resolved])
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return proc.stdout.strip()
