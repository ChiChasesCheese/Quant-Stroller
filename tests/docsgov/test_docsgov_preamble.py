"""Spec for the changelog-preamble + docs-conflict-marker + skip-ci hard gates
(docsgov preamble, qs-4dk / qs-cdk7 item 1).

Evidence (v0.4 review wave): the Cursor fleet's branch-rebuild/cherry-pick tooling repeatedly
ate `docs/changelog.md`'s title/maintenance-convention preamble, or duplicated the header — 4 of
6 PRs in one review chain, plus one `=======` conflict marker that landed on `main` undetected
because `mkdocs --strict` doesn't scan for merge-conflict markers, plus `[skip ci]` leaking from
squashed commit titles into at least 7 merge-commit bodies (silently suppressing main's push CI).
These are *structural* checks on the file/branch as it stands (not narrative), mirroring
`test_docsgov_changelog.py`'s hermetic, list/text-in style.
"""

from __future__ import annotations

from pathlib import Path

from quant.docsgov.preamble import (
    REQUIRED_TITLE,
    check_changelog_preamble,
    check_no_conflict_markers,
    check_no_skip_ci_directives,
)

_GOOD_CHANGELOG = f"""{REQUIRED_TITLE}

这一页是本框架的单一事实来源变更记录。

维护约定(机器强制,不再靠自觉):任何改动 `src/quant/**/*.py` 的 PR,必须在同一 PR
更新本页,新增条目须带 PR link(`#NNN`)+ bullet 列改动。

---

## 2026-07-14 · 示例条目 (#1)

**新增**
- 示例 bullet。
"""


class TestChangelogPreamble:
    def test_good_changelog_passes(self) -> None:
        assert check_changelog_preamble(_GOOD_CHANGELOG) == []

    def test_missing_title_fails(self) -> None:
        damaged = _GOOD_CHANGELOG.replace(REQUIRED_TITLE + "\n\n", "")
        findings = check_changelog_preamble(damaged)
        assert any(f.kind == "changelog-preamble-missing" for f in findings)

    def test_wrong_title_text_fails(self) -> None:
        damaged = _GOOD_CHANGELOG.replace(REQUIRED_TITLE, "# Changelog")
        findings = check_changelog_preamble(damaged)
        assert any(f.kind == "changelog-preamble-missing" for f in findings)

    def test_dropped_maintenance_block_fails(self) -> None:
        """The cherry-pick incident: title survives, the 维护约定 paragraph is eaten."""
        lines = _GOOD_CHANGELOG.splitlines()
        kept = [line for line in lines if "维护约定" not in line]
        damaged = "\n".join(kept)
        findings = check_changelog_preamble(damaged)
        assert any(f.kind == "changelog-preamble-missing" for f in findings)

    def test_maintenance_block_mentioned_only_inside_an_entry_still_fails(self) -> None:
        """维护约定 appearing only *after* the first `## ` entry doesn't count as the preamble."""
        damaged = f"""{REQUIRED_TITLE}

这一页是本框架的单一事实来源变更记录(前言里的那段约定被吞掉了)。

---

## 2026-07-14 · 示例条目 (#1)

**新增**
- 维护约定 mentioned here instead, inside an entry — too late to count.
"""
        findings = check_changelog_preamble(damaged)
        assert any(f.kind == "changelog-preamble-missing" for f in findings)

    def test_duplicated_title_fails(self) -> None:
        """The other incident: a rebuild tool copies the header instead of merging it once."""
        damaged = REQUIRED_TITLE + "\n\n" + _GOOD_CHANGELOG
        findings = check_changelog_preamble(damaged)
        assert any(f.kind == "changelog-preamble-duplicated" for f in findings)

    def test_doc_name_flows_into_findings(self) -> None:
        findings = check_changelog_preamble("nope", doc="docs/changelog.md")
        assert all(f.doc == "docs/changelog.md" for f in findings)


class TestNoConflictMarkers:
    def _write(self, tmp_path: Path, rel: str, text: str) -> None:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def test_clean_docs_tree_passes(self, tmp_path: Path) -> None:
        self._write(tmp_path, "docs/changelog.md", _GOOD_CHANGELOG)
        self._write(tmp_path, "docs/concepts/foo.md", "# Foo\n\nnormal content.\n")
        assert check_no_conflict_markers(tmp_path) == []

    def test_conflict_start_marker_fails(self, tmp_path: Path) -> None:
        self._write(
            tmp_path,
            "docs/changelog.md",
            _GOOD_CHANGELOG + "\n<<<<<<< HEAD\nours\n",
        )
        findings = check_no_conflict_markers(tmp_path)
        assert any(f.kind == "conflict-marker" for f in findings)
        assert any("docs/changelog.md" in f.doc for f in findings)

    def test_conflict_mid_marker_exact_line_fails(self, tmp_path: Path) -> None:
        self._write(
            tmp_path,
            "docs/concepts/foo.md",
            "# Foo\n\nours\n=======\ntheirs\n",
        )
        findings = check_no_conflict_markers(tmp_path)
        assert any(f.kind == "conflict-marker" for f in findings)

    def test_conflict_mid_marker_as_substring_does_not_false_positive(self, tmp_path: Path) -> None:
        """A line merely *containing* `=======` (e.g. a markdown rule inside prose) is not flagged
        — only an exact-match line is a real git conflict marker."""
        self._write(tmp_path, "docs/concepts/foo.md", "# Foo\n\nsee note ======== below\n")
        assert check_no_conflict_markers(tmp_path) == []

    def test_conflict_end_marker_fails(self, tmp_path: Path) -> None:
        self._write(
            tmp_path,
            "docs/concepts/foo.md",
            "# Foo\n\n>>>>>>> feature-branch\n",
        )
        findings = check_no_conflict_markers(tmp_path)
        assert any(f.kind == "conflict-marker" for f in findings)

    def test_no_docs_dir_is_a_noop(self, tmp_path: Path) -> None:
        assert check_no_conflict_markers(tmp_path) == []

    def test_binary_file_under_docs_does_not_crash(self, tmp_path: Path) -> None:
        p = tmp_path / "docs/assets/x.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x01\x02\xff\xfe")
        assert check_no_conflict_markers(tmp_path) == []


class TestNoSkipCiDirectives:
    """The qs-cdk7-item-1 leak: `[skip ci]` on an intermediate commit surviving into a
    squash-merge body that GitHub's default concatenation carries onto main, silently
    suppressing that push's CI."""

    def test_clean_commits_pass(self) -> None:
        messages = ["fix(data): reconcile NVDA adjustment\n\nbody text.\n", "docs: changelog entry"]
        assert check_no_skip_ci_directives(messages) == []

    def test_skip_ci_bracket_form_fails(self) -> None:
        findings = check_no_skip_ci_directives(["wip: iterate on fixture [skip ci]"])
        assert [f.kind for f in findings] == ["skip-ci-directive"]

    def test_ci_skip_variant_fails(self) -> None:
        findings = check_no_skip_ci_directives(["wip [ci skip]"])
        assert [f.kind for f in findings] == ["skip-ci-directive"]

    def test_skip_actions_and_no_ci_variants_fail(self) -> None:
        for msg in ["wip [skip actions]", "wip [actions skip]", "wip [no ci]"]:
            findings = check_no_skip_ci_directives([msg])
            assert [f.kind for f in findings] == ["skip-ci-directive"], msg

    def test_case_insensitive(self) -> None:
        findings = check_no_skip_ci_directives(["wip [SKIP CI]"])
        assert [f.kind for f in findings] == ["skip-ci-directive"]

    def test_directive_in_body_not_just_subject_fails(self) -> None:
        """GitHub scans the whole commit message, not only the first line — so must we."""
        findings = check_no_skip_ci_directives(["fix: real title\n\nforgot to remove [skip ci]"])
        assert [f.kind for f in findings] == ["skip-ci-directive"]

    def test_multiple_offending_commits_each_reported(self) -> None:
        findings = check_no_skip_ci_directives(["a [skip ci]", "b clean", "c [ci skip]"])
        assert [f.kind for f in findings] == ["skip-ci-directive", "skip-ci-directive"]

    def test_empty_list_passes(self) -> None:
        assert check_no_skip_ci_directives([]) == []

    def test_finding_detail_names_the_offending_commit_subject(self) -> None:
        findings = check_no_skip_ci_directives(["fix: wip thing [skip ci]\n\nlonger body"])
        assert findings[0].target == "fix: wip thing [skip ci]"
        assert "--subject" in findings[0].detail and "--body" in findings[0].detail
