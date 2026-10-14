# 在飞的工作:session / worktree / 未合 PR

> 快照日期:**2026-10-13**。本页是人工刷新的操作面,不是构建时自动页——底部有一键重生成命令。开放票的**实时**看板见站点「研究实况 → 票据看板」(构建时读 `bd`)。

## 当前 open PR

| # | 标题 | 分支 | 状态 |
|---|---|---|---|
| #745 | pod(podAA): share-space min-ticket OrderRule + 修 qs-qhxw `BookNautilusEngine` min_fee(qs-2ytu.10) | `pod/podAA_min_ticket` | open |
| #746 | pod(podAB): deep_country/deep_breadth 按实现 bar 率年化,均维持 REJECT(qs-p9ut, qs-2ytu.13) | `pod/podAB_union_annualise` | open |
| #747 | docs: freshness wave B(qs-rdpm) | `docs/qs-rdpm-b` | open |

以 `gh pr list --state open` 为准。

最近合入参考:#741 podX IC 基差书 deployable 版执行闸 PASS(qs-2ytu.12)· #743 podZ 美国养老金月末再平衡 REJECT(qs-2ytu.5)。

## 当前 beads in_progress(摘录)

开放票以 `bd ready --json` / `bd list --status in_progress --json` 为准(快照时 ready 86 张,其中 P1 23 张;in_progress 11 张)。摘录:

| ID | 标题 | 级 |
|---|---|---|
| qs-rdpm | docs freshness wave(~60 页 10-17..19 越 90d 窗) | P1 |
| qs-y1na.2 | Deribit 期权链 raw zone + DeribitOptionChainSource | P1 |
| qs-a1pi | fornax 连不上 IBKR(出口只放行 443) | P1 |
| qs-sq7x | 下一轮首选实验:全球债券期限 carry(预注册已写全) | P1 |
| qs-2ytu.10 | pod(exec):执行缝订单级最低成交额规则 + qs-qhxw 修复(#745 待合) | P2 |
| qs-2ytu.13 | pod(audit):sibling deep_* e2e 的 union 日历年化 | P2 |

## 当前里程碑坐标

- **Alpha Fleet 2026Q4**(epic `qs-2ytu`,进行中):chi-mini PM 按 tick 派 pod 到 fornax;章程/日志见仓内 `research/fleet/`(`CHARTER.md` / `LOG.md`),pod 代码在 `research/pods/`。
- **v0.5→v0.7**(2026-07 末):实盘路线 / ledger 出 worktree / Nautilus 硬依赖 / moments 统一。见 [演进史](onboarding/v05-to-v07-evolution.md)。
- **v0.4**(2026-07-21):闸门补全 + 评审浪潮。见 [v0.4 复盘](milestones/2026-07-21-v0.4-gate-stack-and-review-wave.md)。
- **开放工作 SoT = beads**;`research/backlog/*.md` 已退役并 gitignore。镜像仅 `tickets.jsonl`(无 bd 主机回落)。

## 约定(不变)

- **策略实验轮**:探索中的半成品轮次(带临时 ledger 的实验分支)不落 main;收敛后判决 + 报告(含 REJECT)经 PR 落 main(`research/README.md`「扩充 main 的原则」)。
- **doc-knowledge / 基建**:必须落 main;strict 绿 → rebase 或 squash(按仓规)。
- **卫生**:worktree 跑完即 `git worktree remove`;合入后删本地分支。主 checkout 勿堆 parquet。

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
