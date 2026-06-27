# 架构:设计哲学与 seam 地图

> 这个文件夹是给**程序员**看的架构剖析 —— 不是营销图,是经得起 `grep` 检验的真实结构。我们用一套精确的设计词汇说话:**模块(module)、接口(interface)、深度(depth)、缝(seam)、适配器(adapter)、删除测试(deletion test)**。读完你会知道:这个框架哪里设计得对、哪里有摩擦、为什么,以及一个"高级版本"该长什么样。
>
> 配套:[当前架构与数据流](data-flow.md) · [扩展点逐个剖析](seams.md) · [和主流框架的差异](vs-mainstream.md) · [借鉴 freqtrade 的回测设计](borrowing-from-freqtrade.md) · [freqtrade 全架构对照(逐子系统)](freqtrade-full-comparison.md) · [优化/高级架构](advanced.md)。

## 一句话哲学

**这个仓库是一层"薄胶水",把主流库(yfinance/ccxt/vectorbt/backtrader/DuckDB/Prefect)粘在几个稳定的缝上;换掉任何一个实现,上层都不用动。** 价值不在重造轮子,而在两件事:① 用 **ABC/Protocol** 定义少数几条干净的缝;② 加一层主流库**都没有**的"反自欺"研究纪律(`run_experiment` 闸门 + PIT 基本面 + 跨运行 ledger)。

## 设计词汇(先对齐,后面一直用)

| 词 | 含义 | 怎么判断 |
|---|---|---|
| **模块 module** | 一个有单一职责、隐藏内部、通过接口对话的单元 | — |
| **深 deep** | 接口简单,背后藏着真复杂度(高杠杆) | `load_bars(sym,start,end)` 背后是缓存+补洞+审计 |
| **浅 shallow** | 接口几乎和实现一样复杂(没杠杆) | 一个只转发一次调用的 wrapper |
| **缝 seam** | 能换实现而不动上层的点 | 一个 ABC/Protocol |
| **真缝 vs 假想缝** | **有 ≥2 个适配器 = 真缝**;只有 1 个 = 假想缝 | `BarStore` 有 3 个后端 = 真缝 |
| **删除测试 deletion test** | 删掉它,复杂度是被**集中**还是只是**挪走**? | "集中"=好抽象;"挪走"=浅/多余 |

## 五层 + 一个 chokepoint

```mermaid
flowchart TD
    subgraph IF["接口层"]
        CLI["CLI / Streamlit / Prefect flow / scout"]
    end
    subgraph RES["研究层(本会话所有真实工作发生处)"]
        EXP["run_experiment 闸门<br/>(truncation / data_quality / deflated_sharpe / crowding)"]
        LED["ledger(跨运行记忆)"]
    end
    subgraph SIG["信号层"]
        STR["Strategy ABC(单标的:signals→entries/exits)"]
        FAC["Factor ABC(浅,几乎没人用)"]
    end
    subgraph BT["回测层"]
        VBT["VBTEngine"]; BTE["BTEngine"]; OOS["_oos_returns(harness 自带)"]
    end
    subgraph DATA["数据层(最深、最健康)"]
        DS["DataSource(yf/ccxt/alpaca/yahoo)"]
        BS["BarStore Protocol(duckdb/csv/parquet)"]
        FUN["FundamentalSource(EDGAR PIT)"]
        COST["CostModel(flat/realistic)"]
        Q["quality / artifacts / universe"]
    end
    subgraph EXEC["执行层"]
        ROUT["BrokerRouter→PaperBroker/Alpaca/CCXT"]; RISK["RiskManager"]
    end

    CLI --> EXP & STR
    EXP --> OOS --> BS
    EXP --> COST
    STR --> VBT & BTE --> BS
    FAC -.极少用.-> STR
    DS --> BS
    FUN --> Q
    CLI --> ROUT --> RISK
```

## seam 健康地图(本剖析的核心结论)

| 缝 | 文件 | 适配器数 | 深度 | 删除测试 | 诊断 |
|---|---|---|---|---|---|
| `DataSource` | `data/base.py` | 4(yf/yahoo/ccxt/alpaca) | 深 | 集中 | ✅ 真缝,健康 |
| `BarStore` (Protocol) | `data/storage/base.py` | 3(duckdb/csv/parquet) | 深 | 集中 | ✅ 真缝,结构化类型用得漂亮 |
| `FundamentalSource` | `data/fundamentals/base.py` | 1(EDGAR) | 深 | 集中 | 🟡 假想缝(就 1 个适配器),但底座对 |
| `CostModel`(隐式) | `backtest/costs.py` | 2(flat/realistic) | 深 | 集中 | 🟡 是真缝,但还没抽成 ABC(藏在 `fee_bps: float\|DataFrame`) |
| `Strategy` | `strategy/base.py` | 多(12 个策略) | 中 | 集中 | ⚠️ 健康,**但研究层完全不走它** |
| `Factor` | `alpha/base.py` | ~1 | **浅** | **只是挪走** | ❌ 几乎没用,研究脚本各自手搓 zscore/rank |
| `registry` | `data/registry.py` | 0 用户 | — | — | ❌ **孤儿**:建了但没接进 `ingest`,删了不影响任何东西 |

## 三个最大的摩擦(详见 [优化/高级架构](advanced.md))

1. **两个互不相通的世界**:`Strategy.signals→引擎`(单标的、entries/exits)和 `run_experiment(signal_fn: 面板→权重)`(横截面、闸门)**不共享任何东西** —— harness 只 import 了 `compute_metrics`,自己写了个 `_oos_returns` mini 回测,绕过了 Strategy/Factor/引擎。**本会话 10 个实验全走研究层,官方的 Strategy/引擎缝在研究里是死的。**
2. **`Factor` 是浅模块**:研究信号在脚本里反复手搓 z-score/rank/中性化 —— 真正该有一个深的 **Feature/Signal** 模块把这块复杂度集中,却没有。
3. **`registry` 孤儿 + `default_source_for` 硬编码**:缝建了一半没接上。

下一页:[当前架构与数据流](data-flow.md) —— 把这两个世界的真实数据流画清楚。
