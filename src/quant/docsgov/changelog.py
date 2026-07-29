"""changelog — 代码改动 → changelog 碎片的硬闸(qs-t2s2:towncrier 式碎片目录).

契约(把原 narrative 的 advisory 软提醒升级成硬闸,qs-4dk;存储格式在 qs-t2s2 从单文件
顶部插入改成碎片目录):任何改动 ``src/quant/**/*.py`` 的 PR,**必须在同一 PR 新增一个
``changelog.d/<ticket-or-#PR>.md`` 碎片文件**(不是编辑 ``docs/changelog.md`` 本身),且
碎片要带 **PR link(#NNN 或 /pull/NNN)+ 至少一条 bullet(``- …``)**。

为什么从单文件换成目录:``docs/changelog.md`` 曾经是"所有人都 append 到同一个锚点(标题
下方 ``---`` 之后)"的单文件——这在并行开发下是结构性的串行点,N 个同时打开的 PR 会
互相冲突、每次合入一个都逼其余 N-1 个 rebase(2026-07-27 通宵清票实测:11 个并行 PR、7
次 rebase 往返,CI 成本 O(N²))。碎片目录让每个 PR 写各自的新文件,结构上零冲突。发布
时用 :mod:`scripts.changelog_compile`(纯 stdlib,见该模块)把碎片聚合进
``docs/changelog.md``,聚合完删除已聚合的碎片——``docs/changelog.md`` 本身仍是唯一事实
来源产物,只是不再是编辑现场。

为什么不直接用 towncrier(仓库纪律要求先评估复用):docsgov 包的顶层导入被
``tests/docsgov/test_docsgov_module.py`` 强制成 stdlib-only、且不 import 任何
``quant.*`` 非 docsgov 模块——这是为了让 CI 的轻量 job 能 ``PYTHONPATH=src python3 -m
quant.docsgov`` 零 ``uv sync`` 跑硬闸。towncrier 是第三方包,无论是被 import 还是被
``subprocess`` 调用,都要求它先被装进某个 env——直接违反这条"零依赖硬闸"的架构不变量,
而不只是"跟 griffe 撞版本"这种可绕开的麻烦(参见同期开的 griffe 污染票,同一类问题的
另一个实例)。我们的条目格式(中文 `## 日期 · 标题(ticket,#PR)` + 新增/变更/修复三段
bullet)也和 towncrier 的 issue-number 文件名 + 类别后缀模型对不上,硬套收益不大。所以
本票用几十行 stdlib 聚合逻辑(见 :mod:`scripts.changelog_compile`)+ 本文件改判据,不
新增依赖。

机制:纯文本匹配,不 import 任何 ``quant.*`` 非 docsgov 模块;吃 git diff 的
``changed`` 列表(``narrative.changed_files``)+ 本 PR 新增/改动的碎片文件路径
(``changed`` 里匹配 ``changelog.d/*.md`` 且非保留名的那些)+ 这些碎片的新增行
(``added_fragment_lines``),输出结构化 :class:`Finding`。研究结论(哪些 alpha 活/死)
仍走 research-log 的软 advisory,不在此闸。

PR-link 判据加固(review 修复批次,继 qs-t2s2 之后):原判据只要求碎片新增行里出现"任意
``#\\d+``",qs-uou4 曾靠碎片里一句"复用 qs-x8s7 的 …(qs-spuj,#587)"混过闸——那是引用
**别的票**的 PR 号,不是自己的。CI 在 ``pull_request`` 事件里把
``${{ github.event.pull_request.number }}`` 通过 ``DOCSGOV_PR_NUMBER`` env var 传进来(见
``.github/workflows/ci.yml`` 与 ``__main__.py``),``check_changelog`` 收到就把判据收紧成
"必须是这条 PR 自己的号"(:func:`check_changelog` 的 ``expected_pr`` 参数)。本地跑/拿不到
PR 号时(``expected_pr=None``)退回原判据——硬闸不能因为本地环境缺一个 CI-only 变量就挡住
合法的本地自查。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from quant.docsgov.narrative import touched_capability_code
from quant.docsgov.refs import Finding

#: 碎片目录(仓库根,不在 docs/** 下 —— 与票面措辞一致,也让 mkdocs 的 docs_dir 天然不收它)。
FRAGMENT_DIR = "changelog.d"
#: 聚合产物,``scripts.changelog_compile`` 的写入目标;``preamble.py`` 的骨架闸也认这个路径。
CHANGELOG_PATH = "docs/changelog.md"
#: 碎片路径:``changelog.d/<name>.md``。以 ``_`` 开头的文件名(如 ``_template.md``)是保留名——
#: 模板/说明文件,不是待聚合的条目,判据与 compile 脚本都要跳过。
_FRAGMENT_PATH_RE = re.compile(r"^changelog\.d/([^/]+)\.md$")
#: PR 引用:``#123`` 或 GitHub PR URL ``/pull/123``——GitHub 会把 ``#123`` 自动渲染成链接。
_PR_REF = re.compile(r"#\d+|/pull/\d+")


def is_changelog_fragment(path: str) -> bool:
    """True = ``path`` 是一个待聚合的 changelog 碎片(排除 ``_`` 开头的保留名)。"""
    m = _FRAGMENT_PATH_RE.match(path)
    return m is not None and not m.group(1).startswith("_")


def added_fragment_lines(base: str) -> list[str]:
    """``base...HEAD`` 里本 PR 触碰的每个碎片文件的新增行(去掉前导 ``+``)。

    先拿 ``changelog.d/`` 下改动过的路径,过滤掉保留名,再逐文件跑 diff——这样模板/
    说明文件被顺手改了措辞也不会污染判据要看的"这个碎片有没有 bullet + PR link"。
    git 失败(CI shallow checkout 缺 ``origin/main`` ref → 退 128)时优雅退空,与
    :func:`quant.docsgov.narrative.changed_files` 同策略——拿不到 diff 就不产
    finding,绝不让 ``docsgov all`` 崩在一次 git 调用上。
    """
    names = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD", "--", FRAGMENT_DIR],
        capture_output=True,
        text=True,
        check=False,
    )
    if names.returncode != 0:
        return []

    lines: list[str] = []
    for path in names.stdout.splitlines():
        if not path or not is_changelog_fragment(path):
            continue
        out = subprocess.run(
            ["git", "diff", f"{base}...HEAD", "--", path],
            capture_output=True,
            text=True,
            check=False,
        )
        if out.returncode != 0:
            continue
        lines.extend(
            line[1:]
            for line in out.stdout.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
    return lines


def check_changelog(
    changed: list[str],
    *,
    fragment_added_lines: list[str] | None = None,
    expected_pr: str | None = None,
) -> list[Finding]:
    """改了 src/quant 代码却没在同 PR 新增 changelog 碎片(带 PR link + bullet)→ 硬 finding。

    Args:
        changed: 本 PR 改动的文件列表(``narrative.changed_files``)。
        fragment_added_lines: 本 PR 触碰的 ``changelog.d/*.md`` 碎片的新增行
            (``added_fragment_lines``)。
        expected_pr: 本 PR 在 GitHub 上的号码(纯数字字符串,来自 CI 的
            ``DOCSGOV_PR_NUMBER`` env var,见 ``__main__.py``)。给了就把判据从"随便一个
            ``#\\d+``"收紧成"必须是**这条 PR 自己**的号"——否则像 qs-uou4 那样,碎片里引用
            了别的票的 PR 号(如"复用 qs-x8s7 的 …,见 #587")也能糊弄过关,而它自己的 PR
            号根本没写进碎片。本地跑(没有 PR 号,``expected_pr=None``)时退回原判据:只要求
            "碎片里出现任意 ``#\\d+``",因为本地开发阶段 PR 号可能还不存在——这条闸是硬闸,
            不能因为本地跑不了而挡住合法的本地自查。
    """
    if not touched_capability_code(changed):
        return []  # 非代码改动(纯 docs/tests/config)——不强制 changelog

    fragments_touched = [f for f in changed if is_changelog_fragment(f)]
    if not fragments_touched:
        return [
            Finding(
                FRAGMENT_DIR,
                "changelog-fragment-missing",
                FRAGMENT_DIR,
                "改了 src/quant/ 代码却没在同一 PR 新增 changelog 碎片;新建 "
                "`changelog.d/<ticket-or-#PR>.md`(`## 日期 · 标题` + 新增/变更/修复 bullet + "
                "PR link #NNN;模板见 `changelog.d/_template.md`),发布时由 "
                "`scripts/changelog_compile.py` 聚合进 docs/changelog.md。",
            )
        ]

    lines = fragment_added_lines or []
    has_bullet = any(line.lstrip().startswith("- ") for line in lines)
    if expected_pr is not None:
        own_pr_re = re.compile(rf"(?:#|/pull/){re.escape(expected_pr)}(?!\d)")
        has_pr = any(own_pr_re.search(line) for line in lines)
    else:
        has_pr = any(_PR_REF.search(line) for line in lines)
    if has_bullet and has_pr:
        return []

    missing = []
    if not has_pr:
        missing.append(
            f"本 PR 自己的 PR link(#{expected_pr})——碎片里出现的号码必须是这条 PR 自己的,"
            "引用别的票的 PR 号不算"
            if expected_pr is not None
            else "PR link(#NNN)"
        )
    if not has_bullet:
        missing.append("bullet(- …)")
    return [
        Finding(
            FRAGMENT_DIR,
            "changelog-malformed",
            FRAGMENT_DIR,
            f"changelog.d/ 碎片({', '.join(fragments_touched)})缺 {', '.join(missing)};"
            "格式=`## 日期 · 标题` + 新增/变更/修复 bullet + PR link #NNN。",
        )
    ]


def discover_fragments(root: Path) -> list[Path]:
    """磁盘上现存的、待聚合的碎片文件(排除保留名),按文件名排序。"""
    changelog_d = root / FRAGMENT_DIR
    if not changelog_d.is_dir():
        return []
    return sorted(
        p for p in changelog_d.glob("*.md") if is_changelog_fragment(f"{FRAGMENT_DIR}/{p.name}")
    )
