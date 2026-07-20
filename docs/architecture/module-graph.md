# 4 · 模块依赖图

!!! note "手工维护(2026-07-19 审计刷新)"
    边由真实 import 归并到模块级,**手工维护**(自动化图见 beads `qs-80r`)。raw 路径纪律由
    `tests/data/test_layer_discipline.py` CI 强制。术语:软件分层叫 **tier**;数据段用
    **raw/bars/panel**(ADR-0001/0002)。开放 import 契约 epic:`qs-9i7` / `qs-gkh`。

## 依赖图

箭头 = "import 谁"。同色块 = 同一职责 tier。`SignalFn` + `purged_embargo_split` 已下沉
`quant.core.research`(qs-8sq),故 **strategy ↛ backtest**、**backtest.engine ↛ experiment**。
仍保留的单向边:`backtest → strategy`(`ExitPolicy` / `NautilusEngine` 消费 Strategy ABC)。

```mermaid
flowchart TB
    subgraph foundation["基础 tier"]
        config
        core
    end
    subgraph datatier["数据 tier(raw/bars/panel 的唯一看门人)"]
        data
        vault
    end
    subgraph signal["信号 tier"]
        alpha
        strategy
        macro
    end
    subgraph engine["验证 tier"]
        backtest
        experiment
        risk
        model
        papertrack
    end
    subgraph book["组合/执行 tier"]
        portfolio
        execution
        broker
    end
    subgraph shell["呈现 tier(薄壳)"]
        reports
        web
        scout
        review
        scheduler
    end

    core --> config
    data --> config
    data --> core
    data -.->|gates 类型| experiment
    vault --> config
    strategy --> core
    backtest --> strategy
    backtest --> core
    backtest --> config
    macro --> portfolio
    experiment --> alpha
    experiment --> backtest
    experiment --> data
    experiment --> portfolio
    experiment --> risk
    experiment --> strategy
    experiment --> core
    experiment --> config
    papertrack --> execution
    papertrack --> experiment
    risk --> alpha
    risk --> core
    risk --> data
    model --> portfolio
    execution --> broker
    execution --> core
    broker --> config
    broker --> core
    reports --> experiment
    reports --> model
    reports --> risk
    web --> reports
    scout --> experiment
    scheduler --> experiment
    scheduler --> data
    review --> web
```

旁路未全展开:`sentiment` / `sit` / `factortiming` / `docsgov` / `app` / `cli` / `notify`——入口或专项轴,不承载核心环。

## 模块 → 职责 → 源码

| 模块 | 一句话职责 | 源码 | 深入 |
|---|---|---|---|
| `config` | pydantic-settings + `config/*.yaml` 读取 | [src/quant/config.py](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/config.py) | — |
| `core` | Symbol / 交易日历 / MarketStructure(T+1、涨跌停、no-short) | [src/quant/core](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/core) | [市场结构](seams.md) |
| `data` | DataSource ABC + 各 vendor 源 + BarStore 存储 + 质量体检 + PIT universe | [src/quant/data](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data) | [数据分层](../deep/data-layer-and-automation.md) |
| `vault` | 因子/策略/book 研究工件库(parquet+meta) | [src/quant/vault.py](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/vault.py) | [qlib 实验室](../deep/qlib-alpha-lab.md) |
| `alpha` | Factor ABC + 横截面因子 + 公式编译闸 + 生成器 | [src/quant/alpha](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/alpha) | [API reference](../reference/api.md) |
| `strategy` | Strategy ABC(引擎无关信号)+ 出场管理 ExitPolicy | [src/quant/strategy](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/strategy) | [四大扩展点](seams.md) |
| `macro` | 宏观派生指标(term spread/VRP)+ regime overlay | [src/quant/macro](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/macro) | [宏观与 sizing](../concepts/macro-regime-and-sizing.md) |
| `backtest` | VectorEngine(研究闸)+ NautilusEngine(执行闸)+ 成本模型 | [src/quant/backtest](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/backtest) | [回测引擎](vs-mainstream.md) |
| `experiment` | run_experiment + ledger + promote + DecayMonitor | [src/quant/experiment](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/experiment) | [实验框架 API](../reference/experiment-framework.md) |
| `papertrack` | 前推纸面轨迹(BookSpec / run_track) | [src/quant/papertrack](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/papertrack) | — |
| `risk` | 因子风险模型 F1-F5 | [src/quant/risk](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/risk) | [5 · 风险层](risk-layer.md) |
| `model` | 弱信号集成 | [src/quant/model](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/model) | [信号集成 API](../reference/signal-ensembling.md) |
| `portfolio` | 协方差/构造/pod allocate | [src/quant/portfolio](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/portfolio) | [6 · Pod book](citadel-pod-book.md) |
| `execution` | LiveEngine.tick | [src/quant/execution](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/execution) | — |
| `broker` | BaseBroker + Router + RiskManager | [src/quant/broker](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/broker) | [3 · 扩展缝](seams.md) |
| `reports` | UI 无关报表 | [src/quant/reports.py](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/reports.py) | [API reference](../reference/api.md) |
| `web` | FastAPI + React 研究台 | [src/quant/web](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/web) | [13 · Web 标杆](../engineer/web-console-benchmarks.md) |
| `scout` | 洞见采集 → triage → bd | [src/quant/scout](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/scout) | [Scout 管线](../concepts/video-scout-pipeline.md) |
| `scheduler` | daily health/reconcile/decay patrol | [src/quant/scheduler](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/scheduler) | — |
| `review` | Cloud Review 闭环 | [src/quant/review](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/review) | [Cloud Review](../guides/cloud-review-loop.md) |

在线 drill-down:[DeepWiki(LLM 生成的交互式 wiki)](https://deepwiki.com/ChiChasesCheese/Quant-Stroller)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [2 · 数据面](data-flow.md) |
| 下游 | [5 · 风险层](risk-layer.md) · [6 · Pod book](citadel-pod-book.md) |
| 同域 | [3 · 扩展缝](seams.md) · [能力速查](../reference/capabilities.md) |
| ADR / concepts / deep | [ADR-0004 ledger](../adr/0004-experiment-ledger-event-log-not-rdbms.md) · [领域模型](../concepts/domain-model.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [0 · 入职](../engineer/index.md) · [API reference](../reference/api.md)
- **源码:** 上表各 `src/quant/<mod>` 链接;自动化依赖图见 beads `qs-80r`
- **测试:** `tests/data/test_layer_discipline.py`(raw 路径纪律)
