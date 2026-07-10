"""changelog / research-log 软提醒:CI 里检测「PR 碰了能力边界代码却没更新 changelog」
或「PR 新增了 ledger 判决却没更新 research-log」,只发评论不拦截。

**故意不做硬闸。** 和 `scripts/check_strategy_ledger.py` 同一取舍:changelog/research-log
是需要人工提炼"为什么重要"的叙述性文档,不是能从 diff 机械生成的东西,也做不到判断一个
改动是否真的"改变了能力边界"或"是个新研究方向"——只能给信号,不能替人下判断。硬性拦截
会把大量合理的小改动(重构/修 typo/补测试)判成违规。

两条独立信号,都只在启发式命中时提醒:

1. **changelog**:diff 碰了 `src/quant/**/*.py`(能力/基础设施代码)却没碰
   `docs/changelog.md`。对应该页顶部自己写的维护约定:"代码合入 main 的同一个
   PR 里更新本页"。
2. **research-log**:diff **新增**(不是修改)了 `research/ledger/*.parquet`
   却没碰 `docs/research-log.md`。用"新增"过滤掉同一 family 重跑覆盖旧文件
   产生的噪音——那不是新方向,是既有判决刷新,不需要每次都补文字。

用法(CI 里调用,见 .github/workflows/ci.yml 里的建议接线):
    uv run python scripts/check_docs_sync.py --base origin/main
退出码恒为 0(纯提示性);有信号时把提醒文案打印到 stdout,CI 步骤据此决定要不要
`gh pr comment`。
"""

from __future__ import annotations

import argparse
import re
import subprocess

_CAPABILITY_PATTERN = re.compile(r"^src/quant/.*\.py$")
_LEDGER_PATTERN = re.compile(r"^research/ledger/.*\.parquet$")
_CHANGELOG_PATH = "docs/changelog.md"
_RESEARCH_LOG_PATH = "docs/research-log.md"


def classify_changelog(changed_files: list[str]) -> bool:
    """True = diff 碰了能力代码、但没碰 changelog —— 值得提醒一下。"""
    touched_capability = any(_CAPABILITY_PATTERN.match(f) for f in changed_files)
    if not touched_capability:
        return False
    return _CHANGELOG_PATH not in changed_files


def classify_research_log(changed_files: list[str], added_files: list[str]) -> bool:
    """True = diff 新增了 ledger 判决文件、但没碰 research-log —— 值得提醒一下。"""
    added_ledger = any(_LEDGER_PATTERN.match(f) for f in added_files)
    if not added_ledger:
        return False
    return _RESEARCH_LOG_PATH not in changed_files


def _changed_files(base: str) -> tuple[list[str], list[str]]:
    """Diff `base...HEAD`,返回 (全部改动路径, 仅新增路径)。"""
    out = subprocess.run(
        ["git", "diff", "--name-status", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/main", help="对比基准 ref")
    args = ap.parse_args()

    changed, added = _changed_files(args.base)

    messages = []
    if classify_changelog(changed):
        messages.append(
            "本 PR 改动了 `src/quant/` 下的能力/基础设施代码,但没有更新 `docs/changelog.md`。\n"
            "如果这次改动改变了能力边界(新数据层/新闸门/新 alpha 品类/重大修复),按该页顶部的\n"
            "维护约定该在这个 PR 里补一条;如果只是内部重构/修复/无外部可见行为变化,可以忽略。"
        )
    if classify_research_log(changed, added):
        messages.append(
            "本 PR 新增了 `research/ledger/*.parquet` 判决文件,但没有更新 `docs/research-log.md`。\n"
            "如果这是一个新研究方向的诚实结论(confirmed/lead/rejected),按该页底部的维护约定\n"
            "该在对应表加一行;如果只是既有 family 的补充变体/复核,可以忽略。"
        )

    if messages:
        print("FLAG=true")
        print("\n\n".join(messages))
    else:
        print("FLAG=false")
        print("(no doc-sync signal)")


if __name__ == "__main__":
    main()
