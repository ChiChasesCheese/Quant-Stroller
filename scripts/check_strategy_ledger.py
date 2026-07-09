"""策略改动软提醒:CI 里检测「PR 碰了策略/因子代码但没带 ledger 佐证」,只发评论不拦截。

**故意不做硬闸。** 本仓库的真实节奏是代码和实跑经常分属不同 PR、甚至不同主机
(fornax GPU/CN 数据只在那边):写一个新 factor/strategy 是一个 PR,跑 battery 产出
判决进 ledger 常是后续独立的 PR(这个 session 自己就这么干过好几次)。硬性要求
"同一个 PR 必须两者都有"会把这套已经在用、合理的分工节奏判成违规、制造大量假阳性。

真正的硬闸是 `tests/test_ledger_integrity.py`(existing ledger 的 schema/取值完整性,
跑在既有 pytest CI 里)——保证"存在的 ledger 行不可伪造、字段齐全"。这里只是一条
提醒:如果一个 PR 看起来在做新策略/因子工作却完全没碰 ledger,PR 里留一条评论问一句
"这是探索性代码,还是判决会在后续 PR 补上?"——由人/agent 自己判断是否合理,不卡合并。

用法(CI 里调用,见 .github/workflows/ci.yml):
    uv run python scripts/check_strategy_ledger.py --base origin/main
退出码恒为 0(纯提示性);有信号时把提醒文案打印到 stdout,CI 步骤据此决定要不要
`gh pr comment`。
"""

from __future__ import annotations

import argparse
import re
import subprocess

# 判定为"新策略/因子相关改动"的路径:alpha 具体公式实现 + 全部 strategy 代码 +
# research/ 下扁平的可复跑脚本(battery/sweep/e2e,按 research/README.md 的代码区约定)。
_STRATEGY_PATTERNS = (
    re.compile(r"^src/quant/alpha/.*\.py$"),
    re.compile(r"^src/quant/strategy/.*\.py$"),
    re.compile(r"^research/[^/]+\.py$"),
)
# 登记/基建代码——不是"新策略",改这些不该被提醒(目录/元数据/复用壳层)。
_INFRA_ALPHA_FILES = frozenset(
    {
        "src/quant/alpha/catalog.py",
        "src/quant/alpha/library.py",
        "src/quant/alpha/base.py",
        "src/quant/alpha/spec.py",
        "src/quant/alpha/providers.py",
        "src/quant/alpha/__init__.py",
    }
)
_LEDGER_PATTERN = re.compile(r"^research/ledger/.*\.parquet$")


def classify(changed_files: list[str]) -> bool:
    """True = 这个 diff 碰了策略相关代码、但没有一行 ledger 佐证 —— 值得提醒一下。"""
    touched_strategy = any(
        f not in _INFRA_ALPHA_FILES and any(p.match(f) for p in _STRATEGY_PATTERNS)
        for f in changed_files
    )
    if not touched_strategy:
        return False
    return not any(_LEDGER_PATTERN.match(f) for f in changed_files)


def _changed_files(base: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in out.stdout.splitlines() if line]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/main", help="对比基准 ref")
    args = ap.parse_args()

    changed = _changed_files(args.base)
    if classify(changed):
        print("FLAG=true")
        print(
            "本 PR 改动了策略/因子相关代码,但没有新增 `research/ledger/*.parquet` 判决行。\n"
            "如果这是探索性代码改动(还没实跑,或者判决会在后续独立 PR 补上——本仓库常见\n"
            "节奏,尤其涉及 fornax 数据的实验),可以忽略这条提醒;如果本该有判决,补一个"
            "\n`research/ledger/` 条目再合并。"
        )
    else:
        print("FLAG=false")
        print("(no strategy-without-ledger signal)")


if __name__ == "__main__":
    main()
