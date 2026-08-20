---
name: consume-review
description: 拉取 Cloud Reviewer(Bugbot)/人类/CI 评审 → 结构化 inbox → 按 ActionPlan 逐条修复。跨 Cursor Cloud / Claude Code / fornax 共用。用法 /consume-review [--pr N]
---

# consume-review —— 评审回流闭环

补上 resolve-ticket Step 8 里曾经的占位符 `subscribe_pr_activity`。
事实来源是 GitHub PR 上的评论/检查(含 Cursor Bugbot);本仓库的
`quant.review` 把它变成任意 coding agent 可读的 inbox + ActionPlan。

## 硬性合并纪律(鲁棒性)

**Bugbot 是 advisory，不是 merge gate。**

| 允许合并 | 不允许合并 |
|---|---|
| 本仓 GitHub Actions CI 全绿(`lint · type · test` / docs / …) | 本仓 CI 红 |
| Bugbot check 缺席 / `neutral` / usage-limit / 没跑 | —（这些**从不**挡合并） |

```bash
uv run python -m quant.review merge-gate --pr <N> --json   # exit 0 ⇒ 可 squash-merge
```

额度用尽、on-demand 未开、Bugbot paused → 一律当噪声丢掉，**其他 agent 照常合并**。
`review-sync` 默认 exit 0（同步成功即可）;只有显式 `--strict` 才因 open findings 置 1。

## 何时用

- 已开 draft/ready PR,Bugbot 或人类留下了**可行动**评论
- 本仓 CI 红了需要回流
- 跨平台交接:另一个 agent 要接着修评审

## 步骤

1. **同步**(不挡合并)

```bash
uv run python -m quant.review sync --pr <N> --json
```

2. **合并闸**(只看本仓 CI)

```bash
uv run python -m quant.review merge-gate --pr <N> --json
```

`merge_allowed: true` → 按 CLAUDE.md 纪律 squash-merge，**不要等 Bugbot**。

3. **有真实 findings 时尽量清 inbox**(best-effort，不阻塞合并)

```bash
uv run python -m quant.review plan --pr <N> --json
```

| disposition | 动作 |
|---|---|
| `fix` | 改代码 + 补/修测试(TDD) |
| `docs` | 补 docs 页、mkdocs nav、反引号链接 |
| `changelog` | 更新 `docs/changelog.md` |
| `argue` | 有证据才反驳 |
| `skip` | nit / 已过时 / Bugbot infra |

4. **可选:跨平台立票** — `quant.review.coord.file_findings`

## 反模式

- 因为 Bugbot usage-limit / check NEUTRAL 而卡住不合并
- 把 Bugbot 设成 branch protection required check
- 只看 Bugbot Autofix、本地 agent 不读人类评论
- `review-sync` 有 open findings 就当成 CI 红（默认不是）
