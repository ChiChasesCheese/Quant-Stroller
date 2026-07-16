---
name: consume-review
description: 拉取 Cloud Reviewer(Bugbot)/人类/CI 评审 → 结构化 inbox → 按 ActionPlan 逐条修复。跨 Cursor Cloud / Claude Code / fornax 共用。用法 /consume-review [--pr N]
---

# consume-review —— 评审回流闭环

补上 resolve-ticket Step 8 里曾经的占位符 `subscribe_pr_activity`。
事实来源是 GitHub PR 上的评论/检查(含 Cursor Bugbot);本仓库的
`quant.review` 把它变成任意 coding agent 可读的 inbox + ActionPlan。

## 何时用

- 已开 draft/ready PR,Bugbot 或人类留下了评论
- CI `quality` / checks 红了需要回流
- 跨平台交接:另一个 agent(或你自己的下一轮)要接着修评审

## 步骤

1. **同步**

```bash
uv run quant review-sync --pr <N> --json
# 或: uv run python -m quant.review sync --pr <N> --json
```

需要本地结构闸(新模块设计/测试/文档/changelog/耦合)时:

```bash
uv run quant review-rubric --changed-file src/quant/<pkg>/... --json
```

2. **读计划**(已写入 `.review_inbox/pr-<N>.jsonl`)

```bash
uv run python -m quant.review plan --pr <N> --json
```

3. **逐条处置**(按 severity: blocker → major → minor;nit 默认跳过)

| disposition | 动作 |
|---|---|
| `fix` | 改代码 + 补/修测试(TDD) |
| `docs` | 补 docs 页、mkdocs nav、反引号链接 |
| `changelog` | 更新 `docs/changelog.md`(网站更新日志同源) |
| `argue` | 仅在有证据时在 PR 评论反驳,不改代码 |
| `skip` | nit / 已过时 |

同一 finding 修 2 次仍不过 → 停,fresh context 重开(见 resolve-ticket)。

4. **可选:跨平台立票**

```python
from quant.review.coord import file_findings
from quant.review.inbox import load_inbox
file_findings(load_inbox(pr), runner=bd_runner, module="web")
```

5. **重同步直到 open_count=0**,再走 CI 绿 → merge 纪律。

## 中立评审自检(你在修之前也可以本地跑)

新 `src/quant/<pkg>/` 必须同时满足 design / tests / docs / changelog /
低耦合高内聚 —— `quant.review.rubric.check_rubric` 机器强制,与
`.cursor/BUGBOT.md` 对 Bugbot 的要求一致。

## 反模式

- 只看 Bugbot Autofix、本地 agent 不读 PR 评论
- 把 nit 当 blocker 无限磨
- 修评审时顺手改票外文件(scope creep)
- 更新了代码却忘了 changelog(网站 更新日志会缺条目)
