"""The docs ticket board must show bd as it is AT BUILD TIME, never a stale mirror.

The board froze once already: the page rendered a committed export that nobody had refreshed for
a day, so two tickets kept showing as claimed long after they were closed. The hook now reads bd
directly at build time — these tests pin the two properties that keep that honest: it prefers
live bd, and it degrades to the mirror instead of breaking the build when bd is absent.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

# the hook imports the mkdocs API; the lint/test job installs no docs extra (the docs-build job
# does), so these skip there rather than fail — same convention as the ta/alphas extras.
pytest.importorskip("mkdocs", reason="docs extra not installed")

from mkdocs_hooks import live_research  # noqa: E402


def _rows(status: str = "open") -> list[dict]:
    return [{"_type": "issue", "id": "qs-live", "title": "from live bd", "status": status}]


def test_live_bd_is_preferred_over_the_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live_research, "_live_bd_rows", lambda: _rows())
    page = live_research._gen_tickets()
    assert "bd 实时" in page
    assert "from live bd" in page


def test_missing_bd_falls_back_to_the_mirror_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cloud builder without bd must still produce a page — and must not claim it is live."""
    monkeypatch.setattr(live_research, "_live_bd_rows", lambda: None)
    page = live_research._gen_tickets()
    assert "bd 实时" not in page, "a mirror render must never be labelled live"
    assert "镜像" in page


def test_broken_bd_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    """bd on PATH but unusable (no DB / dolt offline) — the build must degrade, not fail."""
    monkeypatch.setattr(live_research.shutil, "which", lambda _: "/usr/bin/bd", raising=False)

    def _boom(*_a: object, **_k: object) -> None:
        raise subprocess.CalledProcessError(1, "bd")

    monkeypatch.setattr(subprocess, "run", _boom)
    assert live_research._live_bd_rows() is None


def test_mirror_matches_the_export_schema() -> None:
    """The fallback mirror must stay loadable by the same renderer that reads live bd."""
    mirror = Path(__file__).resolve().parents[2] / "research" / "backlog" / "tickets.jsonl"
    rows = [json.loads(ln) for ln in mirror.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert rows, "mirror is the offline fallback — it must not be empty"
    assert all({"id", "status"} <= set(r) for r in rows)
