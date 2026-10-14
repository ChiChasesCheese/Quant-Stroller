# 14 · vectorbt / Nautilus 与本仓引擎搭配

> 2026-07-24。把 **vectorbt**（已退役）与 **NautilusTrader**（确认层 + 未来实盘底座）放进本仓坐标系：
> 各自特性、我们为什么这样接、和 **研究回测 / dry-run / live** 怎么分工、机构级仍缺什么、
> **当前 phase 之后**才值得开的计划票（本稿先列意图，**不写入 beads**）。
>
> 配套：[9 · vs 主流](vs-mainstream.md) · [13 · 实盘 & event-driven](live-and-event-driven.md) ·
> [ADR-0008](../adr/0008-live-event-driven-nautilus-not-lean.md) · [2 · 数据面与流](data-flow.md)。

## 0. 一句话

| 引擎 | 在本仓的角色 | 状态 |
|---|---|---|
| **VectorEngine** | 研究闸唯一默认力学（便宜、可诚实 N） | ✅ 主路径 |
| **Nautilus `BacktestEngine`**（经 `NautilusEngine` / `BookNautilusEngine`） | 执行保真确认闸（`promote` 第二段） | ✅ 已接 |
| **Nautilus `TradingNode`** | event-driven dry-run / live 底座 | 🔄 定案未验收（`qs-lve.17`） |
| **LiveEngine.tick** | 日频 reconcile（目标权重 → 下单） | ✅ 硬化；**冻新功能 → 将来 deprecate** |
| **vectorbt** | — | ❌ 已移出依赖；**不计划当研究主路径回归** |

铁律不变：PASS/REJECT / confirmed 只认 `run_experiment` → ledger → `promote`。
引擎自带 Sharpe / tearsheet **不是**判决 SoT。

---

## 1. vectorbt：特性、我们为何拿掉、何时绝不回归

### 1.1 它擅长什么

| 能力 | 说明 |
|---|---|
| 向量化组合回测 | 矩阵级极快，适合大参数网格 |
| Portfolio / indicator 管道 | 指标与仓位仿真一体 |
| 交互分析 | 大量绩效图、参数热力图 |

灵魂一句话：**给你无限扫参的自由，不拦你过拟合。**

### 1.2 本仓做过什么

引擎收敛（见 `engine-consolidation-design.md`）后：

- `VBTEngine` **物理删除**；`vectorbt` / `backtrader` **移出依赖**。
- 研究默认 → `VectorEngine`；单标的 e2e CLI → `NautilusEngine`。
- 原因不是「向量化不好」——我们自己的研究闸就是向量化；而是 **vectorbt 产品形态 = 无纪律扫参**，与 DSR / 诚实 `n_trials` / 强制 chokepoint **直接对立**。

### 1.3 明确不做

- ❌ 把 vectorbt 装回 `[extra]` 当第二研究入口（绕过 `run_experiment`）。
- ❌ 用 vectorbt 报表替代 ledger / DSR。
- ✅ 若只要「快」：用 `VectorEngine` + `run_batch` / `search`，**N 记进 family**。

---

## 2. NautilusTrader：特性地图（我们用得到的子集）

Nautilus 是 **生产级 event-driven 平台**（Rust 核 + Python），同一套 Strategy/Actor 可跑
backtest / sandbox / live（官方强调 **backtest-live parity**）。本仓只吃其中两环：

```mermaid
flowchart LR
  subgraph research["研究（本仓）"]
    VE[VectorEngine]
    LED[ledger]
  end
  subgraph confirm["确认（已接）"]
    NE[NautilusEngine<br/>BacktestEngine]
    BNE[BookNautilusEngine]
  end
  subgraph live["实盘环（进行中）"]
    TN[TradingNode]
    PA[Portfolio / Analyzer]
    RP[ReportProvider]
  end
  VE --> LED
  LED --> promote[promote]
  promote -->|survivor| NE
  promote -->|XS book| BNE
  TN -.->|qs-lve.17| PA
  TN -.-> RP
```

### 2.1 回测 / 确认侧（已用）

| Nautilus 概念 | 本仓适配器 | 用途 |
|---|---|---|
| `BacktestEngine` | `quant.backtest.nautilus_engine.NautilusEngine` | 单标的 e2e：撮合/滑点/佣金 |
| 多标的 book 仿真 | `BookNautilusEngine` + `book_e2e_check` | 横截面 book：向量 CAGR vs Nautilus CAGR |
| Cache / 成交路径 | 引擎内部 | `promote` 付费确认；**不**进每轮研究采样 |

### 2.2 Live / 分析侧（能力有、生产未挂满）

| Nautilus 能力 | 说明 | 本仓现状 |
|---|---|---|
| **`TradingNode`** | live DataClient + ExecutionClient + OMS 事件核 | 🟡 已有组装件：sandbox 节点 `execution/trading_node.py`（`qs-lve.17` blocked 于真实 data client）、BaseBroker 桥 `broker_exec_client.py`（`qs-lve.18`）、IBKR paper 节点 `ib_node.py`（`qs-lve.19`）；无真钱 live 节点 |
| **Portfolio + PortfolioAnalyzer** | PnL / 收益 / Sharpe / Profit Factor / Win Rate 等 | 回测可读；**live 报告未接 desk** |
| **ReportProvider** | orders/fills/positions/account → DataFrame | 同左；开机对账计划复用四类 Report（ADR-0008） |
| **RiskEngine / TradingState** | OrderDenied、ACTIVE/REDUCING/HALTED | 本仓先有自研 `RiskManager` + arming；Node 上可对齐 |
| **MessageBus / Cache**（可外置 Redis/PG） | 事件与状态 | ⛔ 规模化 defer（propshop） |
| **ExecAlgorithm**（TWAP 等） | 调度算法 | 本仓有 Almgren-Chriss 切片；Node 后可评估原生 TWAP |

### 2.3 我们故意不用 Nautilus 做的事

- 不做研究闸力学（太贵，撑不起诚实多重检验）。
- 不做 PASS/REJECT SoT（那是 ledger）。
- 日频横截面 **暂时**不强制上 Node（见 §4：tick 过渡 → 终态 deprecate）。

---

## 3. 和本仓 backtest + dry-run + live 怎么搭配

### 3.1 分层表

| 层 | 问题 | 引擎 / 模块 | 输出 |
|---|---|---|---|
| **研究闸** | 有没有统计 edge？ | `signal_fn` + `bundle` + `VectorEngine` + gates | ledger 行 / PASS·REJECT |
| **执行确认闸** | 真撮合下还活吗？ | `promote` → `NautilusEngine` / `BookNautilusEngine` | `confirmed` |
| **日频 dry-run / paper** | 部署路径漂不漂？ | `papertrack` → **`LiveEngine.tick`** + `PaperBroker` | reconcile / metrics |
| **日频 live（目标）** | 真钱日频再平衡 | 同 tick 路径 + `venue_mode`/`arming`/boot/`TradeDB` | 实盘成交 |
| **日内 / event-driven** | 盘中反应 | **`TradingNode`** + Strategy 事件回调 | sandbox→live |

`harness.py` **不** import `Strategy` / `Factor` / `NautilusEngine`：咽喉只认 `SignalFn` + `BacktestEngine` 缝。
择时 ABC 经 `strategy/adapter.py` 编译进研究闸；Nautilus 只在 `promote` 第二段进场。

### 3.2 dry-run ↔ live 开关（与引擎无关的一条缝）

唯一开关 = **router 后面挂哪个 broker**（`venue_mode`：`paper` / `sandbox` / `live`），不是第二套策略逻辑。

配套 correctness（P0 已关票，hermetic 已串）：

| 件 | 作用 |
|---|---|
| `venue_mode` + `broker_factory` | 注入 Paper / testnet / 真券商 |
| live-arming | `live_armed` + sandbox 冒烟；fail-closed |
| boot-reconcile | 首单前 venue↔本地对齐，漂移 HALT |
| 单调 TradeDB | 订单状态机；崩溃不重复下单（**录音机 ≠ 第二 OMS**） |
| RiskManager / ProtectionManager | 逐单闸 / book 级锁 |

**TradeDB ≠ OMS 举例**：下单只经 `tick → RiskManager → Router → Broker`；TradeDB 只 `record` 已发生的状态。崩溃重启用 `client_id` 去重 + boot 对账，**从不**自己向交易所 submit。

### 3.3 Nautilus 内置监控 vs 本仓监控

| 关注点 | 本仓 SoT / 工具 | Nautilus（Node 就绪后） |
|---|---|---|
| 研究判决 | ledger / scoreboard / DSR | 不替代 |
| 纸面 vs 期望 | papertrack `reconcile` | Portfolio / Reports 可对齐 |
| 执行成本漂移 | FillTCA → `cost_drift`（report-only） | 事件可算；**改档仍禁止自动** |
| 实盘持仓/PnL 大盘 | `qs-lve.14` 计划进告警 | **PortfolioAnalyzer + ReportProvider** 作执行面投影 |
| ops 心跳 | `quant.notify` / LiveHeartbeat | Node 健康 + 本仓 notify 出口 |

原则：**判决认 ledger；执行态逐步认 Nautilus Cache/Reports；TradeDB 在日频过渡期保留。**

---

## 4. LiveEngine vs TradingNode（终点不是「永久双引擎」）

[ADR-0008](../adr/0008-live-event-driven-nautilus-not-lean.md) 定案：日内走 `TradingNode`；日频 reconcile-tick 形状正确故先保留。
**2026-07-24 addendum** 钉死终点：tick **非永久**——冻新功能 → parity → deprecate（见 ADR 该节；术语 `execution cadence` 在 `CONTEXT.md`）。

| 阶段 | LiveEngine.tick | TradingNode |
|---|---|---|
| **现在（v0.6）** | 日频 papertrack / daily flow 生产路径；**冻新功能**（只修 correctness） | 关键路径：`.9→.10→.11→.17→.13` |
| **验收后** | 保留作 **parity 金样**（同输入 vs Node 日频封装） | 日频 XS 也可经 Node（或薄封装）跑 paper |
| **终态** | **deprecate 删除** | 统一执行底座（研究闸仍为 VectorEngine） |

删除前置（缺一不可）：① `.17`+`.13` 绿；② 日频 book 经 Node 跑通 paper；③ papertrack/scheduler 迁走；④ parity 金样入库。

### 4.1 v0.6 硬关闸（复审共识）

| 关闸 | 票 | 备注 |
|---|---|---|
| Node 链 + 首个日内 paper | `qs-lve.9`…`.17`→`.13` | 验收猪：隔夜动量的**日内执行腿**（钉 `qs-1yp.10`） |
| overnight 真成本重裁 | `qs-z2m8` | 未重裁前 ≠ confirmed |
| Clarabel 误诊洗净 | `qs-6d25` | 撤回 + 正确 γ 重跑（**已关**：#515，REJECT 不变） |
| 非硬关闸 | `qs-kuuy`；`qs-y1na` | 批量并行；期权 **post-v0.6** |
| 架构 deepening | 冻 | batch/neutralize 不抢 Node 带宽（`dry_run` 死字段已删，`qs-v7m0`） |

---

## 5. Hedge-fund level：需要但我们仍薄 / 未实现

分级沿用 [13](live-and-event-driven.md)：`[NN]` 非可协商 · `[SCALE]` 生产成熟 · `[LAT]` 延迟奢侈（propshop defer）。

### 5.1 执行 / OMS（相对 Nautilus/LEAN）

| 缺口 | 级 | 现状 | 备注 |
|---|---|---|---|
| TradingNode sandbox 真闭环 | [NN] | 🟡 sandbox 节点配置已有，真实 data client 未接 | `qs-lve.17`（blocked） |
| Strategy `on_bar`/`on_tick` | [NN] | 🟡 `on_bar` ✅；`on_tick` 未进 ABC | `qs-lve.9`（已关） |
| live L1 feed + tick→bar | [NN] | 🟡 tick→bar ✅（`data/tick/aggregate.py`）；自建 feed 已退役 → Nautilus `DataClient` | `qs-lve.10`/`.11`（已关）；qs-6yyk.2 |
| 实时 MtM/PnL → 告警/ledger 投影 | [NN] | ❌ | `qs-lve.14` |
| amend/in-flight 守护（live 适配器） | [NN] | 🟡 | Node OMS 更完整 |
| 父子单 / OCO / bracket | [SCALE] | ❌ | 非 v0.6 重点 |
| SOR / 多 venue 竞速 | [SCALE]/[LAT] | ❌ | defer |
| SPAN / 组合保证金 | [SCALE] | ❌ | Nautilus 弱项；重衍生品才重开 LEAN |

### 5.2 研究 / 组合（相对机构研究台）

| 缺口 | 级 | 现状 | 备注 |
|---|---|---|---|
| 唯一 promoted book 真成本重裁 | [NN]-诚实 | **`qs-z2m8` REJECT** | overnight_etf 0.76→0.40; DSR fail n_eff≈146 |
| Clarabel 误诊叙事洗净 | [NN]-总账 | ✅ `qs-6d25` 已关 | 撤回 + 缩放重跑（#515），REJECT 不变 |
| 微结构队列/成交量份额撮合 | [SCALE] | ❌ | 向量+Nautilus 皆浅 |
| cvxpy 级完整不等式 QP | [SCALE] | 🟡 | `risk/optimize.py` 的 `constrained_mean_variance`(换手约束 QP,`[opt]` extra,qs-l5z 已关);非通用 cvxpy 建模层 |
| qlib 级 ML 训练库 | [SCALE] | 🟡 | `qlib_lab` 隔离；非主闸 |

### 5.3 已达到「够用 propshop」而不追的

- 纳秒 PTP / 内核旁路 / L3-MBO 全速 — `[LAT]` defer。
- 用 Nautilus/vectorbt 报表替代 DSR — **永久不做**。

---

## 6. 计划票（草稿 · 不持久化 beads）

> **纪律**：下列 ID 为文档占位名。**当前 phase（v0.6 硬关闸）完成前不要 `bd create`。**
> 已存在的 `qs-lve.*` / `qs-z2m8` / `qs-6d25` 继续走现票，不在此重复开单。

### 6.1 当前 phase 硬关闸（已有票 · 只列提醒）

| 已有票 | 内容 |
|---|---|
| `qs-lve.9`→`.10`→`.11`→`.17`→`.13` | 事件回调 → feed → bar → TradingNode sandbox → 首个日内 paper |
| `qs-1yp.10` | 首个 session_aware 日内 alpha（验收猪方向：隔夜动量的**日内执行腿**） |
| `qs-z2m8` | overnight_etf 真成本双闸重裁 — **REJECT(已结)** |
| `qs-6d25` | Clarabel 误诊撤回 + 正确 γ 重跑 — **已结** |

并行不挡关：`qs-kuuy` / batch harness、crypto 期权 `qs-y1na`（历史 DATA-BLOCKED → **post-v0.6**）。

### 6.2 Phase 后候选（本稿占位 · 待开 bd）

| 占位名 | 类型 | 意图 | 依赖 |
|---|---|---|---|
| `plan-nau-desk-projection` | eng | Nautilus PortfolioAnalyzer / ReportProvider → `FileDeskProjection` 旁路（只读，不进判决） | `.17` 绿 |
| `plan-nau-parity-golden` | eng | 日频 book：LiveEngine tick vs Node 封装 **parity 金样**（成交/净值容差） | `.17` + 日频 Node 路径 |
| `plan-migrate-papertrack-node` | eng | `papertrack` / daily book flow 迁离 LiveEngine | parity 金样 |
| `plan-deprecate-liveengine` | eng+docs | 删 `LiveEngine.tick` 生产路径；ADR-0008 addendum；改 data-flow「执行层」表述 | 上两项 |
| `plan-nau-reports-boot` | eng | boot-reconcile 可选改吃 Nautilus 四报告（减少自维 venue diff） | `.17` |
| `plan-tca-nau-sidecar` | eng | Node fill 事件 → 现有 FillTCA / cost_drift 管道 | `.17` |
| `plan-adr-0008-addendum-deprecate-tick` | docs | ~~把「tick 非永久、冻→parity→删」写入 ADR~~ → **已写入** ADR-0008 2026-07-24 addendum（本 PR） | — |
| ~~`plan-reintroduce-vectorbt`~~ | — | **拒绝** | — |

架构 deepening（batch 唯一入口、双 `factor_neutralize` 命名；`LiveEngine.dry_run` 死字段已于 `qs-v7m0` 删除）在 v0.6 关键路径上 **冻结**；phase 后按 hygiene 票捡，不挡 Node。

---

## 7. 决策速查（给未来 agent）

1. 研究采样 → **只** `VectorEngine`；要 Nautilus 细节 → 等 `promote` survivor 或单独 e2e 脚本。
2. 不要为「报表好看」重装 vectorbt。
3. dry-run/live → `venue_mode` + arming；`LiveEngine.dry_run` 已删（`qs-v7m0`），不要复活第二语义开关。
4. TradingNode 未验收前，不宣称 live 监控「已机构级」。
5. 开 §6.2 票之前，先关 §6.1 硬关闸。

---

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [9 · vs 主流](vs-mainstream.md) |
| 同域 | [13 · 实盘引擎](live-and-event-driven.md) · [2 · 数据流](data-flow.md) · [12 · 高级](advanced.md) |
| ADR | [0008 · Nautilus 非 LEAN](../adr/0008-live-event-driven-nautilus-not-lean.md) |
| 概念 | [实验框架](../reference/experiment-framework.md) · [CONTEXT.md](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/CONTEXT.md)（venue_mode / live-arming / TradeDB） |

## 深入阅读

- **站内:** 引擎收敛 / Nautilus 引擎设计见仓库 `docs/superpowers/specs/2026-06-28-engine-consolidation-design.md` 与 `…-nautilus-engine-design.md`（规格目录默认不进站点 nav）
- **源码:** `backtest/engine.py` · `backtest/nautilus_engine.py` · `experiment/promotion.py` · `execution/engine.py` · `execution/broker_factory.py` · `papertrack/track.py`
- **外部:** [Nautilus Reports](https://nautilustrader.io/docs/latest/concepts/reports/) · [Portfolio](https://nautilustrader.io/docs/latest/concepts/portfolio/) · vectorbt 文档（对照「无闸门扫参」即可，勿当本仓依赖）
