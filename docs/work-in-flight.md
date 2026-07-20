# 在飞的工作:session / worktree / 未合 PR

> 快照日期:**2026-07-20**。本页是人工刷新的操作面,不是构建时自动页——底部有一键重生成命令。开放票的**实时**看板见站点「研究实况 → 票据看板」(构建时读 `bd`)。

## 当前 open PR

| # | 标题 | 分支 | 状态 |
|---|---|---|---|
| 375 | scout 三候选过新闸门链 e2e,全 REJECT(qs-jms) | `research/qs-jms-scout-gate` | open |

(列表会变;以 `gh pr list --state open` 为准。)

## 当前 beads ready(摘录,P1)

开放票以 `bd ready --json` 为准(~75 ready 量级,多数挂在 epic `qs-1yp` HF×AI 差距下)。摘录:

| ID | 标题 | 级 |
|---|---|---|
| qs-1yp.22 | qlib_lab P3: pipeline→gate_vault_agent 无人值守环 | P1 |
| qs-1yp.17 | CCXTBroker 精度/最小名义对齐 | P1 |
| qs-1yp.18 | promote 执行闸支持 book_e2e | P1 |
| qs-1yp.15 | Wallets 资本政策接入 LiveEngine | P1 |
| qs-1yp.16 | ProtectionManager 接入生产调度 | P1 |
| qs-1yp.14 | daily Prefect 切 LiveEngine 权重对账 | P1 |
| qs-1yp.10 | Phase-3 首个日内 alpha(session_aware 双闸) | P1 |
| qs-1yp.9 | 容量感知 CIO 资本分配 | P1 |

## 当前里程碑坐标

- **v0.3.0**(2026-07-19):EODHD data warehouse + 跨源对账 + 周度总结。见 [v0.3 周度](milestones/2026-07-19-v0.3-week-review.md) · [EODHD warehouse](milestones/2026-07-19-eodhd-data-warehouse.md)。
- **Alpha-Fleet**(2026-07-18):7 net-new pods,6 REJECT + 1 weak-lead。见 [fan-out 复盘](milestones/2026-07-18-alpha-fleet.md)。
- **开放工作 SoT = beads**;`research/backlog/*.md` 已退役并 gitignore。镜像仅 `tickets.jsonl`(无 bd 主机回落)。

## 约定(不变)

- **策略实验轮**:实验分支 + per-round note,**故意不落 main**;结论出后 PR 可关(分支即档案)。
- **doc-knowledge / 基建**:必须落 main;strict 绿 → rebase 或 squash(按仓规)。
- **卫生**:REJECT PR 即关;worktree 跑完即 `git worktree remove`;合入后删本地分支。主 checkout 勿堆 parquet。

## 一键重新生成这张快照

```bash
git worktree list
gh pr list --state open --limit 40 --json number,title,headRefName,isDraft
bd ready --json | head -c 4000
gh pr list --state all --limit 12
```

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [给 AI Agent](for-agents.md) · [接票工作流](guides/agent-ticket-workflow.md) |
| 下游 | [Cloud Review](guides/cloud-review-loop.md) · [研究总账](research-log.md) |
| 同域 | [里程碑总览](milestones/index.md) · [能力速查](reference/capabilities.md) |
| 实况 | 站点「票据看板」(构建时 bd) |

## 深入阅读 / 学习 / 拓展

- **站内:** [0 · 工程师入职](engineer/index.md) · [routine.md](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/routine.md)(仓根)
- **源码/工具:** `bd ready` · `scripts/refresh_ticket_mirror.sh` · [`quant.review`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/review)
