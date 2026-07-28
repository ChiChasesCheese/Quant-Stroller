"""Spec for the changelog governance gate (docsgov changelog, qs-t2s2 fragment directory).

契约:改了 `src/quant/**/*.py` 代码的 PR,必须在同一 PR 新增一个 `changelog.d/*.md` 碎片
文件,且碎片要带 **PR link(#NNN)+ bullet 列改动**。这是硬闸(把原 narrative 的 advisory
软提醒升级),纯 list 假 diff 喂进去、零 git(镜像 test_check_docs_sync.py)。

qs-t2s2 之前这个闸检查的是 `docs/changelog.md` 本身的新增行;碎片目录把编辑现场换成了
`changelog.d/<ticket>.md`(结构上零冲突),判据随之从"changed 里有 docs/changelog.md"改成
"changed 里有一个非保留名的 changelog.d/*.md"。
"""

from __future__ import annotations

from quant.docsgov.changelog import check_changelog, is_changelog_fragment


def test_code_change_without_fragment_fails() -> None:
    findings = check_changelog(["src/quant/scout/triage.py"], fragment_added_lines=[])
    assert [f.kind for f in findings] == ["changelog-fragment-missing"]
    assert findings[0].doc == "changelog.d"


def test_code_change_with_fragment_pr_link_and_bullet_passes() -> None:
    changed = ["src/quant/scout/triage.py", "changelog.d/qs-abc1.md"]
    added = [
        "## 2026-07-14 · scout 想法漏斗",
        "**新增**",
        "- **`quant.scout.triage`**: raw idea 事件日志 → agent 复审 (#246)",
    ]
    assert check_changelog(changed, fragment_added_lines=added) == []


def test_fragment_touched_but_missing_pr_link_fails() -> None:
    changed = ["src/quant/scout/triage.py", "changelog.d/qs-abc1.md"]
    added = ["- 加了个 triage 漏斗但没写 PR 号"]  # bullet 有,PR link 无
    findings = check_changelog(changed, fragment_added_lines=added)
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "PR link" in findings[0].detail


def test_fragment_touched_but_no_bullet_fails() -> None:
    changed = ["src/quant/scout/triage.py", "changelog.d/qs-abc1.md"]
    added = ["## 2026-07-14 · 标题 (#246)", "一段没有 bullet 的散文"]  # PR link 有,bullet 无
    findings = check_changelog(changed, fragment_added_lines=added)
    assert [f.kind for f in findings] == ["changelog-malformed"]
    assert "bullet" in findings[0].detail


def test_docs_only_change_needs_no_fragment() -> None:
    # 纯文档改动不是代码改动 —— 不强制 changelog 碎片
    assert check_changelog(["docs/concepts/foo.md"], fragment_added_lines=[]) == []


def test_tests_only_change_needs_no_fragment() -> None:
    # tests/ 不在 src/quant —— 改测试不强制 changelog 碎片
    assert check_changelog(["tests/scout/test_scout_triage.py"], fragment_added_lines=[]) == []


def test_pr_url_form_also_counts_as_link() -> None:
    changed = ["src/quant/cli.py", "changelog.d/qs-abc1.md"]
    added = ["- 新命令 (https://github.com/ChiChasesCheese/Quant-Stroller/pull/246)"]
    assert check_changelog(changed, fragment_added_lines=added) == []


def test_template_fragment_does_not_satisfy_the_gate() -> None:
    # 只碰了保留名的模板文件(比如顺手改了措辞)不算"新增了碎片"——防止误判过关。
    findings = check_changelog(
        ["src/quant/scout/triage.py", "changelog.d/_template.md"],
        fragment_added_lines=["- 编辑了模板 (#1)"],
    )
    assert [f.kind for f in findings] == ["changelog-fragment-missing"]


def test_multiple_fragments_only_need_one_valid() -> None:
    # 一个 PR 理论上可以新增多个碎片(比如同时关联两张票);只要合起来的新增行满足
    # bullet + PR link 就过 —— 判据是"这批碎片新增行",不是逐文件独立判定。
    changed = ["src/quant/cli.py", "changelog.d/qs-abc1.md", "changelog.d/qs-abc2.md"]
    added = ["## 2026-07-14 · 标题", "- 改了 A (#1)"]
    assert check_changelog(changed, fragment_added_lines=added) == []


def test_is_changelog_fragment() -> None:
    assert is_changelog_fragment("changelog.d/qs-t2s2.md") is True
    assert is_changelog_fragment("changelog.d/571.md") is True
    assert is_changelog_fragment("changelog.d/_template.md") is False
    assert is_changelog_fragment("docs/changelog.md") is False
    assert is_changelog_fragment("changelog.d/nested/qs-abc1.md") is False
