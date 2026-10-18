# 给 AI Agent 的参考

> 如果你是一个被派来在本仓库做策略研究或改进的 AI agent,这一页是你的操作手册。读完它 + [回测陷阱](concepts/why-backtests-lie.md) 你就能上手。权威纪律在 `routine.md`(12h 跑批 SOP)和 `CLAUDE.md`(架构),本页是导航。

## 你的铁律(违反 = 工作作废)

1. **取数走 `load_bars`,绝不裸抓**。缓存优先,只补缺口。bars 基线住 gitignored `.baseline_cache/`(EODHD 唯一源,`quant.data.provision` 供给,篮子定义在 `config/baseline_universe.yaml`);macro/reference 仍从 main 继承(`market_data/`)。
2. **横截面股票策略必须用 PIT 成分股**(canonical `ohlcv_panels("us.stock", …)`,fornax raw + SP500 PIT 掩码;离 fornax 走 `load_bars` 的是 `sp500_close_panel`),绝不用今天的名单跑历史 —— 否则幸存者偏差判废。
3. **回测前先过数据审计**(`audit_bars` / `audit_universe`),FAIL 级数据判不可用,PR 里贴 JSON 收据。
4. **严谨实验穿 `run_experiment`**,别自己写一次性 harness 各自 winsorize —— 那是碰运气。框架的闸门是机制,不靠自觉。
5. **诚实接受/拒绝**。一个干净的 REJECT 比硬凑的 PASS 有价值。绝不 cherry-pick 时间窗/参数/标的。

## 标准工作流

```
1. 读 routine.md / CLAUDE.md;bd ready --json(开放票,避免重复劳动)
2. 选题(bd ready 顶项,或 scout → triage → ticket)
3. 取数:load_bars(缓存优先) / ohlcv_panels 或 sp500_close_panel(PIT 去偏差)
4. 写信号函数(严格因果)
5. run_experiment(...) → 自动跑四道闸门 → verdict
6. 达标 → 开 PR + 写 research note;不达标 → 同样开 PR 落判决 + 报告(死亡证明进 research/rejected/ 或 pod README;REJECT 是交付物)
7. bd close + bd dolt push;结果进 ledger($QUANT_LEDGER)
8. **写一篇高密度思路讲解**(见下,硬性交付)
```

重活(A股数据、GPU、大计算)在借用服务器 **fornax** 上跑,Claude Code 只在本地:本地编辑 → `git push fornax main`(工作树自动 checkout)→ `scripts/fornax '命令'` 在 zc 环境后 4 卡跑 → stdout/rsync 回传。铁律见图中红框(别污染借来的机器)。

![fornax-remote-loop](diagrams/fornax-remote-loop.drawio)

## 硬性交付:每个思路一篇高密度讲解(CI 强制,不是自觉)

只要你用了一个新思路(**无论 PASS 还是 REJECT**),就必须在 `docs/ideas/<思路名>.md` 写一篇面向**完全不懂金融的人**的讲解,套 [`docs/ideas/_template.md`](ideas/_template.md) 模板。**这条自 2026-07-11 起由机器闸执法**:新 ledger family 不在 `config/docsgov.json` 的 `ideas.pages` 里登记(页面 + nav + index 三件套)→ `uv run python -m quant.docsgov all` **CI 直接红**。同一道闸还会验证你在文档里写的每个反引号引用(文件路径 / `quant.` 模块路径 / CLI 子命令)真实存在——别引用不存在的东西。

> 这是什么(一句话)→ 背后的知识点(从零讲、配生活类比、术语点[术语表](reference/glossary.md))→ 为什么可能有效 / 谁在另一边亏 → 怎么变成信号 → 有什么坑 → **我们实测的结果**(链 research note + ledger,诚实写结论)。

然后在 `mkdocs.yml` 的 nav 和 `docs/ideas/index.md` 的表里各加一行,并在 `config/docsgov.json` 的 `ideas.pages` 登记 family → 页面映射。**被拒的思路同样要写** —— 范例见 [Betting Against Beta](ideas/betting-against-beta.md)(它被拒了,但讲清"为什么不行"同样有价值)。目的:文档库随研究越长越厚,既教不懂金融的人,也成为未来 agent 的参考。

## 四道闸门 = 你的验收标准

| 闸门 | 你要保证 |
|---|---|
| `data_quality` | 数据无残留 >50% 腐坏波动(用清洗过的 artifact) |
| `truncation_invariance` | 信号严格因果,不偷看未来 |
| `deflated_sharpe` | 诚实填 `n_trials`,Sharpe 扛得住多重检验 |
| `crowding` | 留意家族是否已拥挤(同 family 在 ledger 里已有 ≥5 条即 WARN,advisory) |

四道是核心;`run_experiment` 还会挂 `trade_mode`(不可交易方向)、`scoring_coverage`、`realized_beta`、overlay 净增益(`overlay_claim="tail"` 时为尾部增益)等闸,以 verdict 的 gate 报告为准。

## Weak-lead 复核协议 {#weak-lead-protocol}

`REJECT(weak-lead)` 是一个**中间状态**——信号方向可能真实,但败给了量级/多重检验/某个
已知的测量偏差,而不是败给"没有 edge"。它不是"差点成功",也不是可以无限期挂起的悬案:没有
复核路径的 weak-lead 会在几周后被当作"值得再试"重新捡起,却不带原有的多重检验负债——那才是
真正危险的地方。首例执行见 qs-a0ek(`research/scout_gate_c7_readjudicate.py`,复核 qs-5cu 的
C7 FP-BAB)。复核一个 weak-lead 时,四条都不可少:

1. **续记累计 `n_trials`,不得重置**。复核直接沿用原判决写入 ledger 的 `family`(同一条
   research direction),从 `family_history(...)` 读到的历史开始往上加——不开新 family、
   不装作是第一次跑。
2. **声明本轮新增试验数**。在研究笔记/脚本输出里写清楚"这一轮新加了几个 trial",不要只报
   一个含糊的累计总数——读者要能拆出"旧账 vs 新账"。
3. **先修已知的测量偏差,再重新跑**。原判决自曝的偏差(C7 例:滚动 beta 低估导致残余市场暴露)
   必须在重新验证信号之前先处理掉——换更少偏差的估计量(更长窗口/收缩估计/Dimson 与
   Scholes-Williams 提前-滞后修正),或者显式地把残余暴露对冲掉。任何一个都行,但不能跳过
   直接重新验证同一个有偏差的构建。
4. **结论无论正负都回写研究总账**(`docs/research-log.md` + ledger),REJECT 依然是完全合格
   的交付物——不能因为"这次修了偏差"就默认必须 PASS 才配写进去。

**悬而不决必须说明白差什么才能定案**——如果复核完还是 weak-lead,不允许含糊地再挂起来:
明确写出"还差什么证据/多大的样本/多长的历史才能真正定案",让下一次复核(或永久 REJECT)有
明确的触发条件,而不是无限期地当作"未来也许能救"的储备候选。

## 你会踩的坑(前人血泪)

- **`pct_change` 默认前向填充 NaN** → 在掩码面板上跨退市缺口造假收益。永远 `fill_method=None`。
- **腐坏 tick 制造假 alpha**:一个未复权拆股的 7213× tick 曾凭空造出 +0.67 Sharpe。用框架的 artifact 清洗,别信原始价。
- **~~worktree + editable install 的数据泄漏~~(2026-07-11 起不再成立)**:`CsvBarStore()` 默认路径已改为 gitignored 基线缓存(`quant.data.provision`),写数据不会进 git。大批量取数仍建议默认 `DuckDBStore`。
- **绿灯门**:收工前 `uv run pytest -q && uv run ruff check . && uv run ruff format . && uv run mypy src`。**整个仓库现在 mypy-strict 0 错 + ruff 0 错**(已硬化),你的改动必须保持它 0 —— 别引入新错误。
- **删/迁模块前先查 [模块地图](architecture/module-map.md)**:「0 静态 importer」≠「死代码」——agent 常常
  临场 `import` 一个工具模块跑一次就丢,从不留下 import 记录。role=`tool`/`kernel`/`entry` 的模块一律
  不因"没人 import"当作收缩候选(2026-08 收缩战役 qs-6yyk 删错过,这条是补的机制)。

## 跨轮记忆在哪

- `bd ready` —— 开放票(唯一 SoT;文档站票据看板构建时直读 bd)。`research/backlog/tickets.jsonl` 只是无 bd 主机的回落镜像,`scripts/refresh_ticket_mirror.sh` 刷新。
- `docs/research-log.md` + `docs/ideas/` —— 战役结论与思路讲解(**叙事**;勿手抄全量判决表)。
- canonical ledger `$QUANT_LEDGER`(默认 `~/.quant/ledger`,在 worktree 之外,[ADR-0009](adr/0009-canonical-ledger-outside-worktree-git-mirror.md))—— 结构化判决 SoT。仓内只有派生快照 `research/ledger_snapshot.parquet`(`scripts/refresh_ledger_mirror.py` 刷新);旧 `research/ledger/` 已 gitignore。`quant scoreboard` 与 web 记分板经 `readable_ledger()` 按 canonical → 快照回落读取;`mkdocs` 构建投影为 [研究记分板(自动)](live/scoreboard.md)(注意:该构建钩子 `mkdocs_hooks/live_research.py` 目前仍读旧 `research/ledger/`,新 checkout 上投影为空,修复见 bd 票 qs-yegh)。**agent 禁止手维护记分板 markdown 表体**。
- ~~`research/BACKLOG.md` / `backlog/*.md`~~ —— 已退役并 gitignore,勿再写。

## PR 开出之后:读 Cloud Reviewer

开 draft PR 后跑 `uv run python -m quant.review sync --pr <N> --json` 拉评审,再跑
`uv run python -m quant.review merge-gate --pr <N>`——**本仓 CI 绿即可 squash-merge**;Bugbot
额度用尽/没跑/NEUTRAL **绝不**挡合并。有真实 findings 时尽量清 inbox(best-effort)。
详见 [Cloud Review 闭环](guides/cloud-review-loop.md) / `/consume-review`。

## 已知现状(滚动;架构入职见 [0 · 工程师入职](engineer/index.md))

- 经典横截面(BAB / 残差动量 / 52周高点)在 PIT universe 上曾被诚实 REJECT——别重复劳动,除非新机制;细节见研究总账/ideas。
- 拥挤家族仍忌:pairs / tsmom / turn-of-month(以 `crowding_warn` + scoreboard 为准)。
- **有什么数据?先查登记表,别 ssh 现探**:[数据治理 · 数据目录](deep/data-governance.md)(粒度/深度/新鲜度/契约 id/reader)+ `config/data_contracts/`;新数据集 = 新契约 + 目录一行。
- **数据 SOT = fornax raw**;默认 `RawSource`,离主机 `RawUnavailableError`。CI/离线基线:`ensure_remote_baseline()` → `.baseline_cache/`。
- 2026-07-18/19 已落地勿当缺口:DecayMonitor 侧车(`DefaultDecayMonitor`,#314;多余的 Protocol 已于 qs-6yyk.3 删除)、jungle 跨模态、EODHD warehouse 监控/状态页、跨源对账引擎(`qs-m74*`)、beads 唯一开放票(#312)。
- 横截面 artifact:`load_artifact("sp500_pit_adjusted", …)`(PIT + 分红复权 + robust_v2);重建见 `scripts/build_pit_artifact.py`。

## 可用能力

框架已大幅扩容 —— 完整清单见 [能力速查](reference/capabilities.md)。研究时常用的:

- **`run_experiment` 现在更强**:① `construct=` 钩子 —— 在信号后插组合构造/风控(`portfolio.construction.vol_target` / `turnover_blend`、`portfolio.sizing.cap_position` / `max_positions`),与信号复合后**截断闸门自动验因果**;② `engine=` 可换回测引擎(默认 `VectorEngine`);③ 结果 `detail` 现含 `metrics`(完整指标)/ `trades`(交易质量)/ `oos_returns`(门控 OOS 收益序列)。
- **特征别再手搓**:用 `alpha.features`(`cs_zscore` / `neutralize` / `winsorize` / `lag`);多信号组合用 `model.combine`(`ic_weight` / `rolling_ridge`,OOS 因果)。
- **参数搜索走 `experiment.search.sweep`** —— 它机械地把 `n_trials = 网格大小`,DSR 门槛随搜索次数自动升高(你无法绕过 haircut)。`best()` 只返回真 PASS 的那行。
- **诊断**:`backtest.report.format_report(res, benchmark=spy_ret)` 打印 freqtrade 级报表(含 regime + 基准 alpha);`backtest.regime.regime_breakdown` 看危机暴露;`backtest.benchmark.relative_summary` 看 alpha/beta/IR;`backtest.costs.realistic_cost_bps` 给真实成本(大盘别用 Corwin-Schultz,会高估,传 `spread_bps`)。
- **CLI**:`uv run quant experiment` 直接跑 chokepoint + 打印报表。
- **e2e 范式**:每个能力都有 `research/*_e2e.py` 示范(在 committed 数据上跑通 + 因果过闸门),照着写新研究脚本。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 工程师入职](engineer/index.md) · 根 `CLAUDE.md` / `CONTEXT.md` |
| 下游 | [接票工作流](guides/agent-ticket-workflow.md) · [跑实验](guides/run-an-experiment.md) |
| 同域 | [在飞工作](work-in-flight.md) · [Cloud Review](guides/cloud-review-loop.md) |
| ADR / concepts / deep | [ADR-0001](adr/0001-strategy-stack-not-layer.md) · [ADR-0005 scout](adr/0005-scout-idea-funnel-event-log-agent-triage.md) · [能力速查](reference/capabilities.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [研究总账](research-log.md) · [为什么回测会撒谎](concepts/why-backtests-lie.md) · [多重检验](concepts/multiple-testing.md)
- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`experiment/promotion.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/promotion.py)
- **外部:** Bailey DSR/PBO;选题铁律以本页 + `CLAUDE.md` 为准
