"""file_ticket:scout 洞见 → beads ticket(bd 缺席回落 legacy md 通道)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.scout.backlog import file_ticket


def test_files_ticket_via_bd_runner() -> None:
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(args)
        if args[0] == "list":
            return "[]"  # 无同名票
        return "bd-a1b2"  # create 返回 id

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
    assert "research/backlog/data.md" in joined  # 叙事锚点进 description


def test_idempotent_by_title() -> None:
    def runner(args: list[str]) -> str:
        if args[0] == "list":
            return '[{"title": "X 数据轴", "id": "bd-old1"}]'
        raise AssertionError("已存在同名票时不得 create")

    tid = file_ticket(
        "data", title="X 数据轴", body="b", source="s", date="2026-07-13", runner=runner
    )
    assert tid == "bd-old1"


def test_falls_back_to_markdown_without_bd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BD_BIN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("quant.scout.backlog.shutil.which", lambda _: None)
    out = file_ticket("data", title="Y 轴", body="b", source="s", date="2026-07-13", root=tmp_path)
    text = (tmp_path / "data.md").read_text()
    assert "Y 轴" in text and "bd 不可用" in text
    assert out == str(tmp_path / "data.md")


def test_bd_bin_pointing_nowhere_falls_back_to_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BD_BIN 指向不存在的路径时必须回落 md 兜底,而不是留给 subprocess 崩 FileNotFoundError。"""
    monkeypatch.setenv("BD_BIN", str(tmp_path / "no-such-bd"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("quant.scout.backlog.shutil.which", lambda _: None)
    out = file_ticket("data", title="Z 轴", body="b", source="s", date="2026-07-18", root=tmp_path)
    text = (tmp_path / "data.md").read_text()
    assert "Z 轴" in text and "bd 不可用" in text
    assert out == str(tmp_path / "data.md")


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
        'if [ "$1" = "list" ]; then printf "[]"; else printf "qs-home1"; fi\n'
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
        root=tmp_path,
    )

    assert tid == "qs-home1"
    assert str(bd) in calls.read_text()
    assert not (tmp_path / "data.md").exists()


def test_unknown_module_rejected() -> None:
    with pytest.raises(ValueError):
        file_ticket(
            "nope", title="t", body="b", source="s", date="2026-07-13", runner=lambda a: "[]"
        )
