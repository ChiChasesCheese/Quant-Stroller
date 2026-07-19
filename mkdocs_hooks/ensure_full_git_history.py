"""mkdocs hook — un-shallow the git checkout before any git-based plugin/hook reads history.

Runs as **module-level code**, not an event handler: this file is imported (and executed)
while mkdocs is still validating `hooks:`/`plugins:` config, before any plugin's `on_config`
fires — so it always runs before `git-revision-date-localized` and `recent_doc_updates.py`
touch git. Must be the *first* entry under `hooks:` in `mkdocs.yml`.

Why this exists: CI's `docs build (strict)` job sets `fetch-depth: 0`, but the actual deploy
(Cloudflare Workers Build) is configured from its dashboard, outside this repo, and defaults
to a shallow clone. A shallow clone makes every page's "last updated" collapse to the same
value (`git-revision-date-localized`'s `fallback_to_build_date` kicks in for every page alike,
since none of them have real history) — this fixes that at the source instead of requiring a
CF dashboard change we can't make from code.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def _unshallow_if_needed() -> None:
    try:
        is_shallow = (
            subprocess.run(
                ["git", "rev-parse", "--is-shallow-repository"],
                cwd=_ROOT,
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            ).stdout.strip()
            == "true"
        )
        if not is_shallow:
            return
        subprocess.run(
            ["git", "fetch", "--unshallow", "origin"],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        # Best-effort: no remote, no network, or not a git checkout at all — plugins that
        # need history fall back to build-time dates instead of crashing the build.
        return


_unshallow_if_needed()
