"""Minimal bd CLI helpers owned by ``quant.review`` (stdlib only).

Duplicated from the scout/core pattern on purpose: ``tests/review/test_review_module``
forbids importing any ``quant.*`` outside ``quant.review``. Keep this file tiny.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def resolve_bd_actor(*, default: str | None = None) -> str | None:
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
    configured = os.environ.get("BD_BIN")
    if configured:
        found = shutil.which(configured)
        if found is not None:
            return found
        configured_path = Path(configured).expanduser()
        if configured_path.exists() and os.access(configured_path, os.X_OK):
            return str(configured_path)
    found = shutil.which("bd")
    if found is not None:
        return found
    home_bin = Path.home() / ".local" / "bin" / "bd"
    if home_bin.exists():
        return str(home_bin)
    return None


def run_bd(args: list[str], *, actor: str | None = None) -> str:
    bd = bd_executable() or "bd"
    resolved = resolve_bd_actor(default=actor)
    cmd = [bd]
    if resolved:
        cmd.extend(["--actor", resolved])
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return proc.stdout.strip()
