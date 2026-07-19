"""quant.core.bd_cli: actor resolution + bd command assembly."""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.core.bd_cli import bd_executable, resolve_bd_actor, run_bd


def test_resolve_bd_actor_prefers_beads_actor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEADS_ACTOR", "cursor-cloud")
    monkeypatch.setenv("BD_ACTOR", "legacy")
    assert resolve_bd_actor(default="scout-harvest") == "cursor-cloud"


def test_resolve_bd_actor_empty_env_disables_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEADS_ACTOR", "  ")
    assert resolve_bd_actor(default="scout-harvest") is None


def test_resolve_bd_actor_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BEADS_ACTOR", raising=False)
    monkeypatch.delenv("BD_ACTOR", raising=False)
    assert resolve_bd_actor(default="scout-harvest") == "scout-harvest"


def test_run_bd_injects_actor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    bd = home / ".local" / "bin" / "bd"
    bd.parent.mkdir(parents=True)
    calls = tmp_path / "calls.txt"
    bd.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$BD_CALLS"\nprintf "qs-ok"\n')
    bd.chmod(0o755)
    monkeypatch.delenv("BD_BIN", raising=False)
    monkeypatch.delenv("BEADS_ACTOR", raising=False)
    monkeypatch.delenv("BD_ACTOR", raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("BD_CALLS", str(calls))

    out = run_bd(["create", "t"], actor="scout-harvest")
    assert out == "qs-ok"
    logged = calls.read_text()
    assert "--actor scout-harvest" in logged
    assert "create t" in logged


def test_bd_executable_none_when_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BD_BIN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr("quant.core.bd_cli.shutil.which", lambda _: None)
    assert bd_executable() is None
