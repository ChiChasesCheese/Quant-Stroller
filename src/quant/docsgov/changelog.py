"""changelog — 代码改动 → changelog 更新的硬闸.

契约(把原 narrative 的 advisory 软提醒升级成硬闸):任何改动 ``src/quant/**/*.py``
的 PR,**必须在同一 PR 更新 ``docs/changelog.md``**,且新增条目要带 **PR link(#NNN
或 /pull/NNN)+ 至少一条 bullet(``- …``)**。这样 changelog 才能完整记录每个代码
改动(改了什么 · PR 链 · bullet 列改动),而不是靠人自觉。

机制:纯文本匹配,不 import 任何 ``quant.*`` 非 docsgov 模块;吃 git diff 的
``changed`` 列表(``narrative.changed_files``)+ changelog 的新增行
(``added_changelog_lines``),输出结构化 :class:`Finding`。研究结论(哪些 alpha
活/死)仍走 research-log 的软 advisory,不在此闸。
"""

from __future__ import annotations

import re
import subprocess

from quant.docsgov.narrative import touched_capability_code
from quant.docsgov.refs import Finding

_CHANGELOG_PATH = "docs/changelog.md"
#: PR 引用:``#123`` 或 GitHub PR URL ``/pull/123``——GitHub 会把 ``#123`` 自动渲染成链接。
_PR_REF = re.compile(r"#\d+|/pull/\d+")


def added_changelog_lines(base: str) -> list[str]:
    """``base...HEAD`` diff 里 ``docs/changelog.md`` 的新增行(去掉前导 ``+``)。

    git 失败(CI shallow checkout 缺 ``origin/main`` ref → 退 128)时优雅退空,
    与 :func:`narrative.changed_files` 同策略——拿不到 diff 就不产 finding,绝不让
    ``docsgov all`` 崩在一次 git 调用上。"""
    out = subprocess.run(
        ["git", "diff", f"{base}...HEAD", "--", _CHANGELOG_PATH],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        return []
    return [
        line[1:]
        for line in out.stdout.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def check_changelog(
    changed: list[str],
    *,
    changelog_added_lines: list[str] | None = None,
) -> list[Finding]:
    """改了 src/quant 代码却没在同 PR 记 changelog(带 PR link + bullet)→ 硬 finding。

    Args:
        changed: 本 PR 改动的文件列表(``narrative.changed_files``)。
        changelog_added_lines: ``docs/changelog.md`` 的新增行(``added_changelog_lines``)。
    """
    if not touched_capability_code(changed):
        return []  # 非代码改动(纯 docs/tests/config)——不强制 changelog

    if _CHANGELOG_PATH not in changed:
        return [
            Finding(
                _CHANGELOG_PATH,
                "changelog-missing",
                _CHANGELOG_PATH,
                "改了 src/quant/ 代码却没更新 docs/changelog.md;每个代码改动都要在同一 PR 记一条"
                "(`## 日期 · 标题` + 新增/变更/修复 bullet + PR link #NNN)。",
            )
        ]

    lines = changelog_added_lines or []
    has_bullet = any(line.lstrip().startswith("- ") for line in lines)
    has_pr = any(_PR_REF.search(line) for line in lines)
    if has_bullet and has_pr:
        return []

    missing = []
    if not has_pr:
        missing.append("PR link(#NNN)")
    if not has_bullet:
        missing.append("bullet(- …)")
    return [
        Finding(
            _CHANGELOG_PATH,
            "changelog-malformed",
            _CHANGELOG_PATH,
            f"changelog 新增条目缺 {', '.join(missing)};格式=`## 日期 · 标题` + "
            "新增/变更/修复 bullet + PR link #NNN。",
        )
    ]
