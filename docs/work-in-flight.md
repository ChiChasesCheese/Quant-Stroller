# 在飞的工作:session / worktree / 未合 PR 状况

> 快照(2026-07-03)。并行的 Claude session / worktree / PR 很多,这一页把"谁在飞、哪些该合、哪些该清"讲清楚,避免重复劳动和垃圾堆积。**它是快照,不是自动更新的** —— 底部有一键重新生成的命令。

## 先懂一条约定:为什么有 60 个未合 PR 却不是"积压"

本仓库有两条相反的轮子(见 [CLAUDE.md](for-agents.md) 的记忆约定):

- **策略实验轮**:每个策略/研究想法开一个 `agent/strategy-*` 或 `claude/*` 分支,带 **parquet ledger + per-round note**,**故意不落 main**。它们以 **DRAFT PR** 的形式沉淀成"研究档案/试过什么"的痕迹 —— 所以 **~50 个 `[strategy]`/`[research]` DRAFT PR 是设计如此,不需要合**。
- **doc-knowledge 轮 + 基建**:canonical 知识和框架代码**必须**落 main(文档站从 main 构建)。

**结论**:60 个未合 PR 里,真正 actionable 的只有少数 **feature / docs / REJECT**;其余是研究痕迹,保留即可。

## 需要处理的 PR(actionable)

| PR | 类型 | 建议 |
|---|---|---|
| **#77** Execution model + Citadel-methodology roadmap + F1 风险模型 | roadmap / 大件 | 在飞的主线;拆小、逐步 review 合入(别一次性大 merge) |
| **#68** feat(experiment): honesty pre-gate in the promotion funnel | feature | review → 若与现 harness 一致则合 main |
| **#60** docs: full freqtrade architecture comparison | docs | **大概率已被 main 的 `architecture/freqtrade-full-comparison.md` 取代 → 核对后关闭** |
| #71 #69 #66 #63 #59 #58 | **REJECT / rejected** | 结论已进 ledger/BACKLOG → **关闭 PR**(留分支即可) |

> 判断法:标题带 `feat(`/`docs:`/`ci:` 且不带 REJECT → 该合;带 `[strategy]`/`[research]` 或 `REJECT` → 研究痕迹或该关。

## 研究实验 PR(有意不合,~50 个,归档即可)

`#9–#57` 里的 `[strategy]` / `[research]` 全部属于此类:pairs-trading / tsmom / turn-of-month / xs_reversal / vol-managed / cointegration…… 它们是"试过什么、什么结论"的档案。**别去合;要查某个方向之前的结论,直接读对应 PR 的 note。** 高分的(如 #49 tsmom NVDA 1.30、#22 KO/PEP 1.48)也多是单标的/未过衰减检验,不等于 confirmed(见 [alpha 生死周期](deep/where-alpha-comes-from.md))。

## Worktrees(22 个,多数可清)

`git worktree list` 下 `.claude/worktrees/agent-*` 有 20+ 个,绝大多数是**跑完就没清的 agent 临时工作树**。命名的几个:`macro-data-layer`、`agent/strategy-2026-06-26-{bab,high52w,high52w-pit,residual-momentum-pit}`(对应已 REJECT 的因子)。

**清理**(确认无未提交改动后):
```bash
git worktree list                       # 先看
git worktree prune                      # 清掉已删目录的记录
# 逐个移除某个确认没用的:
git worktree remove .claude/worktrees/agent-XXXX
```

## 本地分支(冗余不少)

`worktree-agent-*` 本地分支一堆(跟随上面的 worktree);命名分支:`execution-models`(=#77)、`freqtrade-parity`、`intraday-data-layer`、`nautilus-engine`、`arch-deepening`、`pr77-backup`、`gh-pages`(过期,文档站走 Cloudflare 不用 Pages,可删)。

```bash
git branch -d gh-pages                  # 删掉过期的 Pages 分支
git branch --merged main | grep -v main # 已并入 main、可安全删的分支
```

## 一键重新生成这张快照

```bash
git worktree list
gh pr list --state open --limit 80 --json number,title,headRefName
git branch -a
gh pr list --state all --limit 15        # 最近合并/关闭的
```

## 卫生建议

1. **REJECT PR 定期关闭**(结论已在 ledger,分支留着即可)—— 现在 open 列表被研究痕迹淹没,actionable 的看不清。
2. **worktree 跑完即 `remove`** —— 22 个是攒出来的。
3. **命名分支合入或删除后同步删本地** —— 避免 `git branch -a` 噪音。
4. 真正要盯的只有 **#77 主线** 和少数 feature PR。
