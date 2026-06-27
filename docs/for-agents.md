# 给 AI Agent 的参考

> 如果你是一个被派来在本仓库做策略研究或改进的 AI agent,这一页是你的操作手册。读完它 + [回测陷阱](concepts/why-backtests-lie.md) 你就能上手。权威纪律在 `routine.md`(12h 跑批 SOP)和 `CLAUDE.md`(架构),本页是导航。

## 你的铁律(违反 = 工作作废)

1. **取数走 `load_bars`,绝不裸抓**。缓存优先,只补缺口。基线数据已在 `market_data/`,你从 main 继承。
2. **横截面股票策略必须用 PIT 成分股**(`sp500_close_panel`),绝不用今天的名单跑历史 —— 否则幸存者偏差判废。
3. **回测前先过数据审计**(`audit_bars` / `audit_universe`),FAIL 级数据判不可用,PR 里贴 JSON 收据。
4. **严谨实验穿 `run_experiment`**,别自己写一次性 harness 各自 winsorize —— 那是碰运气。框架的闸门是机制,不靠自觉。
5. **诚实接受/拒绝**。一个干净的 REJECT 比硬凑的 PASS 有价值。绝不 cherry-pick 时间窗/参数/标的。

## 标准工作流

```
1. 读 routine.md / CLAUDE.md / research/BACKLOG.md(跨轮记忆,避免重复劳动)
2. 选题(BACKLOG 顶项,或 scout 找新方向)
3. 取数:load_bars(缓存优先) / sp500_close_panel(去偏差)
4. 写信号函数(严格因果)
5. run_experiment(...) → 自动跑四道闸门 → verdict
6. 达标 → 开 PR + 写 research note;不达标 → research/rejected/ + 不开 PR
7. 回写 BACKLOG;结果进 ledger
8. **写一篇大白话思路讲解**(见下,硬性交付)
```

## 硬性交付:每个思路一篇大白话讲解

只要你用了一个新思路(**无论 PASS 还是 REJECT**),就必须在 `docs/ideas/<思路名>.md` 写一篇面向**完全不懂金融的人**的讲解,套 [`docs/ideas/_template.md`](ideas/_template.md) 模板:

> 这是什么(一句话)→ 背后的知识点(从零讲、配生活类比、术语点[术语表](reference/glossary.md))→ 为什么可能有效 / 谁在另一边亏 → 怎么变成信号 → 有什么坑 → **我们实测的结果**(链 research note + ledger,诚实写结论)。

然后在 `mkdocs.yml` 的 nav 和 `docs/ideas/index.md` 的表里各加一行。**被拒的思路同样要写** —— 范例见 [Betting Against Beta](ideas/betting-against-beta.md)(它被拒了,但讲清"为什么不行"同样有价值)。目的:文档库随研究越长越厚,既教不懂金融的人,也成为未来 agent 的参考。

## 四道闸门 = 你的验收标准

| 闸门 | 你要保证 |
|---|---|
| `data_quality` | 数据无残留 >50% 腐坏波动(用清洗过的 artifact) |
| `truncation_invariance` | 信号严格因果,不偷看未来 |
| `deflated_sharpe` | 诚实填 `n_trials`,Sharpe 扛得住多重检验 |
| `crowding` | 留意家族是否已拥挤(50+ 历史实验在 ledger 里) |

## 你会踩的坑(前人血泪)

- **`pct_change` 默认前向填充 NaN** → 在掩码面板上跨退市缺口造假收益。永远 `fill_method=None`。
- **腐坏 tick 制造假 alpha**:一个未复权拆股的 7213× tick 曾凭空造出 +0.67 Sharpe。用框架的 artifact 清洗,别信原始价。
- **worktree + editable install 的数据泄漏**:本地并行 agent 用 `CsvBarStore()` 默认路径会写进主仓库。生产 cloud 沙箱独立则无此问题。大批量取数用默认 `DuckDBStore`(gitignored),别灌 git。
- **绿灯门**:收工前 `uv run pytest -q && uv run ruff check . && uv run ruff format . && uv run mypy src`。新文件必须 clean(仓库有 ~26 个 pre-existing alpaca/grid/config mypy 错误,不是你的)。

## 跨轮记忆在哪

- `research/BACKLOG.md` —— 散文式:done / rejected / todo,选题前必读避免重复。
- `research/ledger/*.parquet` —— 结构化:每次实验的可查询记录(verdict / sharpe / 各闸门)。

## 已知现状(2026-06)

- 三个经典横截面因子(BAB / 残差动量 / 52周高点)在去偏差 PIT universe 上**已被诚实拒绝**(不是数据偏差,是真没 edge)。别再做,除非有新机制。
- 拥挤家族:pairs(30+)、tsmom(16+)、turn-of-month(11+)。别再碰。
- **横截面研究用 canonical 数据集**:`load_artifact("sp500_pit_adjusted", "<version>", root="data/artifacts")` —— point-in-time 成分 + **分红复权** + robust_v2 清洗 + 版本化。版本号/覆盖/丢弃的垃圾票/缺口见 `research/pit_data_quality.md`,重建用 `scripts/build_pit_artifact.py`。bulk parquet gitignored(从 manifest 可复现)。
- 数据清洗:`clean_panel` v2(`robust_v2`)—— 整列丢掉"反复 >100% 单日"的垃圾票(Yahoo 对退市股的垃圾,如 TIE/CFC),`data_quality` 闸门按 >100% 卡"不可能"数据。**腐坏不是未复权拆股**(Yahoo close 已拆股复权,是退市股的垃圾 feed)。

---

**深入**:[架构与数据流](concepts/architecture-and-data-flow.md) · [为什么回测会撒谎](concepts/why-backtests-lie.md) · [跑一个实验](guides/run-an-experiment.md)
