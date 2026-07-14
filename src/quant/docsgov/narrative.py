"""narrative — changelog / research-log 叙述性软提醒(advisory,绝不硬闸).

从 ``scripts/check_docs_sync.py`` 原样吸收进 docsgov 模块(脚本降级为薄 shim,CI
契约不变:stdout 首行 ``FLAG=true/false``)。**保持 advisory 的理由不变**:这两页是
需要人工提炼"为什么重要"的叙述,无法从 diff 机械判断;硬拦会把重构/修 typo 全判违规。
机器可判的规则(引用存在性 / ideas 覆盖 / review 时限)在同包的三个硬闸里。
"""

from __future__ import annotations

import re
import subprocess

_CAPABILITY_PATTERN = re.compile(r"^src/quant/.*\.py$")
_LEDGER_PATTERN = re.compile(r"^research/ledger/.*\.parquet$")
_CHANGELOG_PATH = "docs/changelog.md"
_RESEARCH_LOG_PATH = "docs/research-log.md"


def touched_capability_code(changed_files: list[str]) -> bool:
    """True = diff 碰了 ``src/quant/**/*.py`` 能力代码。changelog 硬闸的触发判据。"""
    return any(_CAPABILITY_PATTERN.match(f) for f in changed_files)


def classify_changelog(changed_files: list[str]) -> bool:
    """True = diff 碰了能力代码、但没碰 changelog。

    2026-07-14 起 changelog 由 :mod:`quant.docsgov.changelog` 硬闸执行(改代码必须记
    changelog + PR link + bullet);本函数只留作分类器(供闸与测试复用),不再进
    :func:`render` 的软 advisory。
    """
    if not touched_capability_code(changed_files):
        return False
    return _CHANGELOG_PATH not in changed_files


def classify_research_log(changed_files: list[str], added_files: list[str]) -> bool:
    """True = diff 新增了 ledger 判决文件、但没碰 research-log —— 值得提醒一下。"""
    added_ledger = any(_LEDGER_PATTERN.match(f) for f in added_files)
    if not added_ledger:
        return False
    return _RESEARCH_LOG_PATH not in changed_files


def changed_files(base: str) -> tuple[list[str], list[str]]:
    """Diff ``base...HEAD``,返回 (全部改动路径, 仅新增路径)。

    ``base`` 不可解析时(CI 的 shallow checkout 里 ``origin/main`` ref 常缺失,三点 diff
    退出 128)优雅降级为"无改动"——impact/narrative 是 advisory 层,拿不到 diff 就不产 finding,
    绝不能让整个 ``docsgov all`` 硬闸崩在一次 git 调用上。"""
    out = subprocess.run(
        ["git", "diff", "--name-status", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        return [], []
    changed: list[str] = []
    added: list[str] = []
    for line in out.stdout.splitlines():
        if not line:
            continue
        status, _, path = line.partition("\t")
        if not path:
            continue
        changed.append(path)
        if status.startswith("A"):
            added.append(path)
    return changed, added


def render(base: str) -> str:
    """The advisory report the CI comment step consumes (first line = FLAG).

    changelog 已由 :mod:`quant.docsgov.changelog` 硬闸执行,不再在此软提醒(避免双报);
    research-log 仍是软 advisory——研究结论「为什么重要」无法从 diff 机械判断。
    """
    changed, added = changed_files(base)
    messages = []
    if classify_research_log(changed, added):
        messages.append(
            "本 PR 新增了 `research/ledger/*.parquet` 判决文件,但没有更新 `docs/research-log.md`。\n"
            "如果这是一个新研究方向的诚实结论(confirmed/lead/rejected),按该页底部的维护约定\n"
            "该在对应表加一行;如果只是既有 family 的补充变体/复核,可以忽略。"
        )
    if messages:
        return "FLAG=true\n" + "\n\n".join(messages)
    return "FLAG=false\n(no doc-sync signal)"
