# 模块依赖图(drill-down 索引)

!!! note "手工维护(2026-07-08)"
    下图的边由 `grep "^from quant\." src/quant/<mod>` 从真实 import 一次性导出、归并到模块级,
    **手工维护**——改了跨模块 import 请顺手更新本页。数据 tier 的硬规则(raw 路径只许 data 模块碰)
    不靠这张图,由 `tests/data/test_layer_discipline.py` 在 CI 强制。术语:软件架构分层叫 **tier**,
    数据分段用名词 **raw/bars/panel**(见 [ADR-0001](../adr/0001-strategy-stack-not-layer.md)、
    [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md))。

## 依赖图

箭头 = "import 谁"。同色块 = 同一职责 tier;`strategy ⇄ backtest` 的双向边是真实存在的
(`strategy/adapter.py` 借 `SignalFn` 类型、`backtest/exit_backtest.py` 借 `ExitPolicy`),
不是画错。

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
    end
    subgraph book["组合/执行 tier"]
        portfolio
        execution
        broker
    end
    subgraph shell["呈现 tier(薄壳)"]
        reports
        web
    end

    core --> config
    data --> config
    data --> core
    data -.->|gates 类型| experiment
    vault --> config
    strategy --> backtest
    backtest --> strategy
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
```

外围模块(`scheduler` / `scout` / `sentiment` / `app` / `cli` / `notify`)是入口或旁路服务,
不承载核心依赖流,未入图。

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
| `experiment` | run_experiment 门禁(purged-CV/DSR/PBO)+ ledger + promote | [src/quant/experiment](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/experiment) | [实验框架 API](../reference/experiment-framework.md) |
| `risk` | 因子风险模型 F1-F5(拟合/中性化/归因/瞬态) | [src/quant/risk](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/risk) | [风险层接缝](risk-layer.md) |
| `model` | 弱信号集成(blend_weights/ensemble) | [src/quant/model](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/model) | [信号集成 API](../reference/signal-ensembling.md) |
| `portfolio` | 权重分配(ERC/vol-target)+ 手数 sizing | [src/quant/portfolio](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/portfolio) | [Pod book](citadel-pod-book.md) |
| `execution` | LiveEngine 执行环(信号→订单) | [src/quant/execution](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/execution) | — |
| `broker` | BaseBroker ABC + Paper/Alpaca/CCXT + BrokerRouter + RiskManager | [src/quant/broker](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/broker) | [四大扩展点](seams.md) |
| `reports` | UI 无关报表模块(factor_lab/ensemble_lab,Streamlit/CLI/web 共用) | [src/quant/reports.py](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/reports.py) | [API reference](../reference/api.md) |
| `web` | FastAPI 后端 + React 外壳的服务面(子项目 A) | [src/quant/web](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/web) | [B/C 选型标杆](../engineer/web-console-benchmarks.md) |

在线 drill-down:[DeepWiki(LLM 生成的交互式 wiki)](https://deepwiki.com/ChiChasesCheese/Quant-Stroller)。
