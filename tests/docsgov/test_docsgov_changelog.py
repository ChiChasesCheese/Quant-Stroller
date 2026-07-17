"""Spec for the changelog governance gate (docsgov changelog).

契约:改了 `src/quant/**/*.py` 代码的 PR,必须在同一 PR 更新 `docs/changelog.md`,
且新增条目要带 **PR link(#NNN)+ bullet 列改动**。这是硬闸(把原 narrative 的
advisory 软提醒升级),纯 list 假 diff 喂进去、零 git(镜像 test_check_docs_sync.py)。
"""

from __future__ import annotations

from quant.docsgov.changelog import check_changelog


def test_code_change_without_changelog_fails() -> None:
    findings = check_changelog(["src/quant/scout/triage.py"], changelog_added_lines=[])
    assert [f.kind for f in findings] == ["changelog-missing"]
    assert findings[0].doc == "docs/changelog.md"


def test_code_change_with_pr_link_and_bullet_passes() -> None:
    changed = ["src/quant/scout/triage.py", "docs/changelog.md"]
    added = [
        "## 2026-07-14 · scout 想法漏斗",
        "**新增**",
        "- **`quant.scout.triage`**: raw idea 事件日志 → agent 复审 (#246)",
    ]
    assert check_changelog(changed, changelog_added_lines=added) == []


def test_changelog_touched_but_missing_pr_link_fails() -> None:
    changed = ["src/quant/scout/triage.py", "docs/changelog.md"]
    added = ["- 加了个 triage 漏斗但没写 PR 号"]  # bullet 有,PR link 无
    findings = check_changelog(changed, changelog_added_lines=added)
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "PR link" in findings[0].detail


def test_changelog_touched_but_no_bullet_fails() -> None:
    changed = ["src/quant/scout/triage.py", "docs/changelog.md"]
    added = ["## 2026-07-14 · 标题 (#246)", "一段没有 bullet 的散文"]  # PR link 有,bullet 无
    findings = check_changelog(changed, changelog_added_lines=added)
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "bullet" in findings[0].detail


def test_docs_only_change_needs_no_changelog() -> None:
    # 纯文档改动不是代码改动 —— 不强制 changelog
    assert check_changelog(["docs/concepts/foo.md"], changelog_added_lines=[]) == []


def test_tests_only_change_needs_no_changelog() -> None:
    # tests/ 不在 src/quant —— 改测试不强制 changelog
    assert check_changelog(["tests/scout/test_scout_triage.py"], changelog_added_lines=[]) == []


def test_pr_url_form_also_counts_as_link() -> None:
    changed = ["src/quant/cli.py", "docs/changelog.md"]
    added = ["- 新命令 (https://github.com/ChiChasesCheese/Quant-Stroller/pull/246)"]
    assert check_changelog(changed, changelog_added_lines=added) == []
