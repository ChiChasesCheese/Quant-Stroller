# 4 · 模块依赖图

!!! note "构建时自动生成(边 = 事实来源) + CI 契约(qs-gkh)"
    下方 mermaid 在每次 `mkdocs build` / docs CI 时由 AST 扫描 `src/quant` import 图重生
    (`quant.docsgov.module_graph` → `mkdocs_hooks/module_graph.py`)。**生成边是 SoT**；
    DeepWiki / LLM 架构图仅叙事补充，**不是契约**。包级 tier / 禁止边 / 无环由
    **import-linter** 强制(`.importlinter`,`uv run lint-imports`)——首选 grimp,勿再装 tach。
    raw 路径纪律仍由 `tests/data/test_layer_discipline.py` 强制。
    术语:软件分层叫 **tier**；数据段用 **raw/bars/panel**(ADR-0001/0002)。
    epic:`qs-9i7`。`data→experiment` **无 ignore**——GateResult 已下沉 `core.audit`
    (`qs-5aq`,#410);其余 ignore 只减不增。

## 依赖图

箭头 = "import 谁"。同色块 = 同一职责 tier(仅排版,非 CI 闸)。`GateResult`+`Severity` 住在
`quant.core.audit`(foundation),data/experiment 两侧 re-export——**无** `data → experiment`
边(qs-5aq)。`SignalFn` + `purged_embargo_split` 已下沉 `quant.core.research`(qs-8sq),故
**strategy ↛ backtest**、**backtest.engine ↛ experiment**。`trades_from_weights` 已下沉
`quant.portfolio.core`(qs-2ql),`quant.backtest.trades` 仅 re-export——**portfolio ↛
backtest**;`backtest → portfolio` 仍是允许的单向边(`backtest.regime` 消费
`portfolio.risk_metrics`)。仍保留的单向边:`backtest → strategy`(`backtest/nautilus_engine.py` 消费 Strategy ABC,
`backtest/commands.py` 的 CLI 用 `SmaCrossover`)。双向边若仍出现在生成图中,是真实 import 耦合,不是
画错。

<!-- AUTOGEN:MODULE_GRAPH:BEGIN -->
<!-- edges injected at mkdocs build — do not hand-edit -->
<!-- AUTOGEN:MODULE_GRAPH:END -->

旁路 / 专项轴若出现在生成图的 `side` 子图中(`factortiming` / `macroflow` /
`docsgov` / `probes` / `cli` / `notify` / `config_markets` 等),表示源码里确有跨包 import;未出现则当时无边。

## 模块 → 职责 → 源码

| 模块 | 一句话职责 | 源码 | 深入 |
|---|---|---|---|
| `config` | pydantic-settings + `config/*.yaml` 读取 | [src/quant/config.py](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/config.py) | — |
| `core` | Symbol / 交易日历 / MarketStructure / audit(`GateResult`+`Severity`) | [src/quant/core](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/core) | [市场结构](seams.md) |
| `data` | DataSource ABC + 各 vendor 源 + BarStore 存储 + 质量体检 + PIT universe | [src/quant/data](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data) | [数据分层](../deep/data-layer-and-automation.md) |
| `vault` | 因子/策略/book 研究工件库(parquet+meta) | [src/quant/vault.py](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/vault.py) | [qlib 实验室](../deep/qlib-alpha-lab.md) |
| `alpha` | Factor ABC + 横截面因子 + 公式编译闸 + 生成器 | [src/quant/alpha](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/alpha) | [API reference](../reference/api.md) |
| `strategy` | Strategy ABC(引擎无关信号)+ 出场管理 ExitPolicy | [src/quant/strategy](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/strategy) | [四大扩展点](seams.md) |
| `macro` | 宏观派生指标(term spread/VRP)+ regime overlay | [src/quant/macro](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/macro) | [宏观与 sizing](../concepts/macro-regime-and-sizing.md) |
| `backtest` | VectorEngine(研究闸)+ NautilusEngine(执行闸)+ 成本模型 | [src/quant/backtest](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/backtest) | [回测引擎](vs-mainstream.md) |
| `experiment` | run_experiment + ledger + promote + book_e2e + DefaultDecayMonitor | [src/quant/experiment](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/experiment) | [实验框架 API](../reference/experiment-framework.md) |
| `papertrack` | 前推纸面轨迹(BookSpec / run_track) | [src/quant/papertrack](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/papertrack) | — |
| `risk` | 因子风险模型 F1-F5 | [src/quant/risk](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/risk) | [5 · 风险层](risk-layer.md) |
| `model` | 弱信号集成 | [src/quant/model](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/model) | [信号集成 API](../reference/signal-ensembling.md) |
| `portfolio` | 协方差/构造/pod allocate;纯变换 `core.trades_from_weights` | [src/quant/portfolio](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/portfolio) | [6 · Pod book](citadel-pod-book.md) |
| `execution` | LiveEngine.tick + BrokerRouter + RiskManager + Nautilus 实盘节点 | [src/quant/execution](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/execution) | — |
| `broker` | BaseBroker + Paper/Alpaca/CCXT 适配器 + order_state 状态机 | [src/quant/broker](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/broker) | [3 · 扩展缝](seams.md) |
| `reports` | UI 无关报表 | [src/quant/reports](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/reports) | [API reference](../reference/api.md) |
| `web` | FastAPI + React 研究台 | [src/quant/web](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/web) | [13 · Web 标杆](../engineer/web-console-benchmarks.md) |
| `scout` | 洞见采集 → triage → bd | [src/quant/scout](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/scout) | [Scout 管线](../concepts/video-scout-pipeline.md) |
| `scheduler` | daily health/reconcile/decay patrol | [src/quant/scheduler](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/scheduler) | — |
| `review` | Cloud Review 闭环 | [src/quant/review](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/review) | [Cloud Review](../guides/cloud-review-loop.md) |

在线 drill-down(叙事,非契约):[DeepWiki(LLM 生成的交互式 wiki)](https://deepwiki.com/ChiChasesCheese/Quant-Stroller)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [2 · 数据面](data-flow.md) |
| 下游 | [5 · 风险层](risk-layer.md) · [6 · Pod book](citadel-pod-book.md) |
| 同域 | [3 · 扩展缝](seams.md) · [能力速查](../reference/capabilities.md) |
| ADR / concepts / deep | [ADR-0004 ledger](../adr/0004-experiment-ledger-event-log-not-rdbms.md) · [领域模型](../concepts/domain-model.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [0 · 入职](../engineer/index.md) · [API reference](../reference/api.md) · [13 · Web 标杆](../engineer/web-console-benchmarks.md)(子项目 C)
- **源码:** 上表各 `src/quant/<mod>` 链接;生成器 `src/quant/docsgov/module_graph.py`
- **测试:** `tests/docsgov/test_module_graph.py`(漂移闸)+ `tests/data/test_layer_discipline.py`(raw 路径纪律) ·
  `tests/architecture/test_import_linter_contract.py` + `uv run lint-imports`(包级 tier)
