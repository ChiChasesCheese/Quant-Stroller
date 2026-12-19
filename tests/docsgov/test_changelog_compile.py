"""Spec for scripts/changelog_compile.py — fragment aggregation (qs-t2s2).

`compile_fragments(root)` is pure (no writes, no deletes) so these tests build a throwaway
`docs/changelog.md` + `changelog.d/*.md` tree under `tmp_path` and assert on the returned
(fragments, new_text) — the CLI's write/delete side effects are exercised separately by the
real self-bootstrap compile documented in the PR (this repo's own `changelog.d/qs-t2s2.md`),
not duplicated here as a mocked-filesystem test of `main()`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.changelog_compile import _pr_number, compile_fragments

_CHANGELOG_HEAD = """# 更新日志 (Changelog)

维护约定: 每条一句话。

---

## 2026-07-01 · 既有条目一

- 既有 bullet 一 (#1)
"""


def _make_root(tmp_path: Path, changelog: str = _CHANGELOG_HEAD) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "changelog.md").write_text(changelog, encoding="utf-8")
    (tmp_path / "changelog.d").mkdir()
    return tmp_path


def test_no_fragments_returns_original_unchanged(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    fragments, new_text = compile_fragments(root)
    assert fragments == []
    assert new_text == _CHANGELOG_HEAD


def test_template_fragment_is_never_compiled(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    (root / "changelog.d" / "_template.md").write_text("## 9999-01-01 · not a real entry\n")
    fragments, new_text = compile_fragments(root)
    assert fragments == []
    assert "not a real entry" not in new_text


def test_single_fragment_spliced_before_first_entry(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    (root / "changelog.d" / "qs-t2s2.md").write_text(
        "## 2026-07-28 · changelog 碎片目录(qs-t2s2,#600)\n\n- 新增碎片机制 (#600)\n"
    )
    fragments, new_text = compile_fragments(root)
    assert [p.name for p in fragments] == ["qs-t2s2.md"]
    # spliced above the pre-existing 07-01 entry, below the preamble/`---`
    assert new_text.index("2026-07-28") < new_text.index("2026-07-01")
    assert new_text.index("---") < new_text.index("2026-07-28")
    assert "既有 bullet 一" in new_text  # old history untouched


def test_multiple_fragments_sorted_newest_first(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    (root / "changelog.d" / "qs-aaa1.md").write_text(
        "## 2026-07-20 · 较早的碎片(qs-aaa1,#601)\n\n- A (#601)\n"
    )
    (root / "changelog.d" / "qs-bbb2.md").write_text(
        "## 2026-07-27 · 较晚的碎片(qs-bbb2,#602)\n\n- B (#602)\n"
    )
    fragments, new_text = compile_fragments(root)
    assert [p.name for p in fragments] == ["qs-bbb2.md", "qs-aaa1.md"]
    assert (
        new_text.index("2026-07-27") < new_text.index("2026-07-20") < new_text.index("2026-07-01")
    )


def test_same_day_fragments_sorted_by_pr_number_not_filename(tmp_path: Path) -> None:
    """qs-uou4 review finding: 10 same-day fragments used to tie-break on filename, which has
    nothing to do with merge order. ``qs-zzz-early.md`` (alphabetically last, but the LOWER PR
    number / earlier merge) must compile ahead of ``qs-aaa-late.md`` (alphabetically first, but
    the HIGHER PR number / later merge) — i.e. PR-number descending wins over filename."""
    root = _make_root(tmp_path)
    (root / "changelog.d" / "qs-zzz-early.md").write_text(
        "## 2026-07-28 · 较早合入但文件名靠后(qs-zzz-early,#585)\n\n- 早 (#585)\n"
    )
    (root / "changelog.d" / "qs-aaa-late.md").write_text(
        "## 2026-07-28 · 较晚合入但文件名靠前(qs-aaa-late,#592)\n\n- 晚 (#592)\n"
    )
    fragments, new_text = compile_fragments(root)
    assert [p.name for p in fragments] == ["qs-aaa-late.md", "qs-zzz-early.md"]
    assert new_text.index("#592") < new_text.index("#585")


def test_same_day_fragment_missing_pr_number_sorts_last_and_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _make_root(tmp_path)
    (root / "changelog.d" / "qs-aaa-nopr.md").write_text(
        "## 2026-07-28 · 忘了写自己 PR 号的碎片(qs-aaa-nopr)\n\n- 没有 PR 号的 bullet\n"
    )
    (root / "changelog.d" / "qs-zzz-haspr.md").write_text(
        "## 2026-07-28 · 有 PR 号的碎片(qs-zzz-haspr,#593)\n\n- 有 (#593)\n"
    )
    fragments, new_text = compile_fragments(root)
    # alphabetically qs-aaa-nopr would sort first — must NOT, since it has no PR number.
    assert [p.name for p in fragments] == ["qs-zzz-haspr.md", "qs-aaa-nopr.md"]
    assert new_text.index("#593") < new_text.index("忘了写自己 PR 号")
    assert "qs-aaa-nopr.md has no parsable PR number" in capsys.readouterr().err


def test_pr_number_takes_max_of_multiple_references() -> None:
    # A self-reference is always the largest number in the text (referencing another ticket only
    # points at an already-merged older PR, never the future).
    text = "## 标题(qs-uou4,#588)\n\n- 复用 qs-spuj 的 ex_date_free_window (qs-spuj,#587)\n"
    assert _pr_number(text) == 588


def test_pr_number_none_when_absent() -> None:
    assert _pr_number("## 标题(qs-abc1)\n\n- 忘了写 PR 号\n") is None


def test_two_parallel_fragments_are_independent_files(tmp_path: Path) -> None:
    """Demonstrates the structural claim: two branches each adding one fragment never touch
    the same line — unlike the old single-file top-insert, there is nothing here for a
    rebase to conflict on (git-level proof is in the PR description; this asserts the
    file-level shape that makes that true: distinct paths, independently parseable)."""
    root = _make_root(tmp_path)
    frag_a = root / "changelog.d" / "qs-branch-a.md"
    frag_b = root / "changelog.d" / "qs-branch-b.md"
    frag_a.write_text("## 2026-07-28 · branch A change(qs-branch-a,#701)\n\n- A (#701)\n")
    frag_b.write_text("## 2026-07-28 · branch B change(qs-branch-b,#702)\n\n- B (#702)\n")
    assert frag_a.read_bytes() != frag_b.read_bytes()
    fragments, new_text = compile_fragments(root)
    assert {p.name for p in fragments} == {"qs-branch-a.md", "qs-branch-b.md"}
    assert "branch A change" in new_text
    assert "branch B change" in new_text
