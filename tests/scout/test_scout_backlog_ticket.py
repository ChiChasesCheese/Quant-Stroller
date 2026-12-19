"""file_ticket: scout insight -> beads ticket (hard failure when bd is absent, no md fallback)."""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.scout.backlog import BeadsUnavailableError, file_ticket


def test_files_ticket_via_bd_runner() -> None:
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(args)
        if args[0] == "list":
            return "[]"  # no ticket with the same name
        return "bd-a1b2"  # create returns the id

    tid = file_ticket(
        "data",
        title="X 数据轴",
        body="机制一句话",
        source="arXiv:1",
        date="2026-07-13",
        runner=runner,
    )
    assert tid == "bd-a1b2"
    create = next(c for c in calls if c[0] == "create")
    assert "X 数据轴" in create[1]
    joined = " ".join(create)
    assert "module:data" in joined and "type:research" in joined
    assert "origin:scout" in joined
    assert "module: data" in joined  # description carries the module field


def test_idempotent_by_title() -> None:
    def runner(args: list[str]) -> str:
        if args[0] == "list":
            return '[{"title": "X 数据轴", "id": "bd-old1"}]'
        raise AssertionError("must not create when a ticket with the same name already exists")

    tid = file_ticket(
        "data", title="X 数据轴", body="b", source="s", date="2026-07-13", runner=runner
    )
    assert tid == "bd-old1"


def test_raises_when_bd_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BD_BIN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("quant.core.bd_cli.shutil.which", lambda _: None)
    with pytest.raises(BeadsUnavailableError, match="bd is not available"):
        file_ticket("data", title="Y 轴", body="b", source="s", date="2026-07-13")
    assert not (tmp_path / "data.md").exists()


def test_bd_bin_pointing_nowhere_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A BD_BIN pointing at a non-existent path must fail hard, not write markdown."""
    monkeypatch.setenv("BD_BIN", str(tmp_path / "no-such-bd"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("quant.core.bd_cli.shutil.which", lambda _: None)
    with pytest.raises(BeadsUnavailableError, match="bd is not available"):
        file_ticket("data", title="Z 轴", body="b", source="s", date="2026-07-18")
    assert not (tmp_path / "data.md").exists()


def test_uses_home_local_bd_when_path_lookup_misses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    bd = home / ".local" / "bin" / "bd"
    bd.parent.mkdir(parents=True)
    calls = tmp_path / "bd-calls.txt"
    bd.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$0 $*" >> "$BD_CALLS"\n'
        # actor injection puts --actor before the subcommand
        'for a in "$@"; do case "$a" in list) printf "[]"; exit 0;; esac; done\n'
        'printf "qs-home1"\n'
    )
    bd.chmod(0o755)

    monkeypatch.delenv("BD_BIN", raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    monkeypatch.setenv("BD_CALLS", str(calls))

    tid = file_ticket(
        "data",
        title="Home bd ticket",
        body="b",
        source="s",
        date="2026-07-17",
    )

    assert tid == "qs-home1"
    assert str(bd) in calls.read_text()


def test_unknown_module_rejected() -> None:
    with pytest.raises(ValueError):
        file_ticket(
            "nope", title="t", body="b", source="s", date="2026-07-13", runner=lambda a: "[]"
        )
