#!/bin/sh
# `sh .githooks/doctor.sh` —— 回答一个问题:**这台机器上真正会跑的钩子,是不是这个仓的钩子?**
#
# 为什么需要它(qs-indz):core.hooksPath 是仓级配置,而它可以指向三种地方,其中两种是坏的:
#   1. 相对值 `.githooks`      —— 对的:按**当前工作树**解析,每个 worktree 用自己的那份;
#   2. 绝对路径 `/abs/.../.githooks` —— 坏:钉死在**某一个 checkout 的工作树**上,
#      于是所有 worktree agent 跑的是那个 checkout **当前停在哪个 commit** 上的钩子,
#      而主 checkout 长期不在 main 上。仓里的分发器(.githooks/<hook>)会把这种情况救回来,
#      但**前提是那个 checkout 里已经有分发器**;
#   3. 一份**拷贝**(例如 `bd hooks install` 会把 .githooks/* 复制进 .beads/hooks/ 再把
#      core.hooksPath 指过去)—— 最坏:那是一个**安装当时的快照**,此后 .githooks 的任何演进
#      都看不见,而它长得和「配好了」一模一样。分发器救不了它,因为 git 根本不会读到 .githooks。
#
# 这三种在 `git config --get core.hooksPath` 的输出里长得差不多,所以要一句一句问出来。
set -e

cd "$(git rev-parse --show-toplevel)"
configured=$(git config --get core.hooksPath || true)
status=0

if [ -z "$configured" ]; then
    echo "✗ core.hooksPath 未设置 —— 本地闸完全没跑。"
    echo "    修:git config core.hooksPath .githooks"
    exit 1
fi

echo "core.hooksPath = $configured"

case "$configured" in
    /*)
        echo "⚠ 是**绝对路径**:它钉在某一个 checkout 的工作树上,不跟着你所在的 worktree 走。"
        echo "    分发器会在运行时重定向回本工作树(见 .githooks/<hook> 顶部),但更干净的修法是:"
        echo "        git config core.hooksPath .githooks     # 相对值,按工作树解析"
        status=1
        ;;
    .githooks)
        echo "✓ 是相对值 —— 每个 worktree 用自己的那份钩子。"
        ;;
    *)
        echo "⚠ 既不是 .githooks 也不是绝对路径,人工确认一下它指到哪。"
        status=1
        ;;
esac

for hook in pre-commit pre-push; do
    effective="$configured/$hook"
    case "$configured" in /*) : ;; *) effective="$(pwd)/$configured/$hook" ;; esac
    if [ ! -x "$effective" ]; then
        echo "✗ $hook:$effective 不存在或不可执行 —— git 会**静默跳过**它。"
        status=1
        continue
    fi
    # 拷贝检测:分发器会 exec 本工作树的 hooks.d/;一份拷贝不会。
    if grep -q "hooks.d/$hook" "$effective" 2>/dev/null; then
        echo "✓ $hook:是分发器,会执行本工作树的 .githooks/hooks.d/$hook。"
    else
        echo "✗ $hook:**不是分发器** —— 很可能是一份安装当时的拷贝(bd hooks install 会这么做)。"
        echo "    它看起来配好了,但 .githooks/ 此后的任何改动它都看不见。"
        echo "    修:重新安装那个集成(例如 bd hooks install),或改用 git config core.hooksPath .githooks"
        status=1
    fi
done

[ "$status" -eq 0 ] && echo "✓ 本地钩子链健康。"
exit "$status"
