# 在飞的工作:session / worktree / 未合 PR 状况

> 快照(2026-07-13,由 bd beads 系统 + `gh pr list` 驱动)。它是快照,不是自动更新的 —— 底部有一键重新生成的命令。

## 当前 open PR(2026-07-13)

| # | 标题 | 分支 | 状态 |
|---|---|---|---|
| 187 | 可部署市场中性 PEAD + 跨市场 book 整合 | `feature_sbxch` | open,CI core fail |
| 204 | 基线篮子扩容:90 → S&P 500 PIT 全集(~1200 名) | `book-portfolio-framework-8u26wi` | draft |
| 214 | Universal shadow 差分测试台(手写引擎 vs 库) | `worktree-introduce-vectorbt` | draft |
| 224 | video-insights 只把 upsert 新增行送 digest | `claude/qs-gg8-video-insights-dedup` | draft,docs strict fail |
| 227 | 契约 timezone 两端强制 | `claude/qs-eeg-contract-tz-enforce` | draft,CI 全绿 |

## 当前 beads 认领 P0(2026-07-13)

| ID | 标题 | 状态 | 认领 |
|---|---|---|---|
| qs-n02 | CN PEAD guidance 硬化/部署 | in_progress | PR#187 |
| qs-9zt | IF/IC 股指期货对冲腿 | blocked | 与 PR#187 重叠,不开工 |
| qs-eeg | 契约 timezone 两端强制 | in_progress | PR#227 |
| qs-gg8 | video-insights 全量重拉 bug | in_progress | PR#224 |

## 当前快照(2026-07-13,v0.2.0 数据平台化里程碑之后)

- **里程碑**:`v0.2.0`(2026-07-12)——数据段更名 raw/bars/panel(ADR-0002)、数据契约
  + catalog + 现实对账体检(#210)、fornax 跨资产 loaders(#209)、ADR-0003 warehouse
  dbt-duckdb 薄切片(#213)。
- **open PR 3 个**(2026-07-13 卫生清理后:#197/#177/#168 REJECT draft 已关、#211 关
  superseded by #213):#214 shadow 差分测试台(draft)、#204 基线篮子扩容(draft,claimed
  票 qs-ccn)、#187 可部署市场中性 PEAD(in-flight,claimed 票 qs-n02)。
- **票据系统(#219)**:开放票 2026-07-13 起在 beads(`bd ready --json` 挑活、`--claim`
  认领;CLAUDE.md「Backlog 票据系统」);文档站有自动渲染的「票据看板快照」页;
  `research/backlog/PRIORITIES.md` 退役为迁移基线快照。

## 历史:v0.1.0 fresh start(2026-07-04)清理做了什么

2026-07-04 把仓库收敛成 0.1 baseline(见 GitHub release `v0.1.0`):

- **PR 清零**:~66 个 open PR → **0**。研究痕迹类(`[strategy]`/`[research]`/REJECT,#2–#67、#69–#71、#80、#81)批量关闭——**分支和 per-round note 全部保留**(档案不丢),结论在 ledger / scoreboard / 文档站;#77 由 #78 取代合入(Citadel 风险层 F1–F5 + 执行经济学 + 六 tab 研究面板);#68 由 #79 取代合入(promotion 的诚实前置闸);#60 已被 main 的 freqtrade 对照页覆盖。
- **Worktree 清理**:23 → **2**(主 checkout + 一个活跃 session)。4 个 worktree 里残留的未提交 ledger parquet 已打包到 `research/worktree_ledger_leftovers_20260704.tar.gz`(未跟踪)后才移除。
- **本地分支**:~30 → 3(`main`、活跃分支、`pr77-backup` 历史备份);已合并/被吸收的全部删除。远端的 `agent/strategy-*`、`claude/*`、`execution-models` 分支保留作研究档案。

## 现在的约定(0.1 起,0.2 后不变)

两条轮子不变(见 [CLAUDE.md](for-agents.md)):

- **策略实验轮**:实验分支 + per-round note,**故意不落 main**。变化:**结论出来后 PR 直接关**(分支即档案),别让 open 列表再涨回 60。
- **doc-knowledge 轮 + 基建**:canonical 知识和框架代码必须落 main(文档站从 main 构建),PR 走 strict 绿 → rebase 合并。

**卫生三条**:REJECT PR 即关;worktree 跑完即 `git worktree remove`;分支合入后删本地。

## 一键重新生成这张快照

```bash
git worktree list
gh pr list --state open --limit 80 --json number,title,headRefName
git branch -a | head -30
gh pr list --state all --limit 15        # 最近合并/关闭的
```
