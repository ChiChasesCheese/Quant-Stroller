# 架构:设计哲学与 seam 地图

> 这个文件夹是给**程序员**看的架构剖析 —— 不是营销图,是经得起 `grep` 检验的真实结构。我们用一套精确的设计词汇说话:**模块(module)、接口(interface)、深度(depth)、缝(seam)、适配器(adapter)、删除测试(deletion test)**。读完你会知道:这个框架哪里设计得对、哪里有摩擦、为什么,以及一个"高级版本"该长什么样。
>
> 配套:[当前架构与数据流](data-flow.md) · [扩展点逐个剖析](seams.md) · [和主流框架的差异](vs-mainstream.md) · [借鉴 freqtrade 的回测设计](borrowing-from-freqtrade.md) · [freqtrade 全架构对照(逐子系统)](freqtrade-full-comparison.md) · [优化/高级架构](advanced.md)。

## 一句话哲学

**这个仓库是一层"薄胶水",把主流库(yfinance/ccxt/NautilusTrader/DuckDB/Prefect/Streamlit)粘在几个稳定的缝上;换掉任何一个实现,上层都不用动。** 价值不在重造轮子,而在两件事:① 用 **ABC/Protocol** 定义少数几条干净的缝;② 加一层主流库**都没有**的"反自欺"研究纪律(`run_experiment` 闸门 + PIT 基本面 + 跨运行 ledger)。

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
    subgraph BT["回测层(正典两引擎)"]
        VEC["VectorEngine(研究+闸门)"]; NAU["NautilusEngine(执行保真)"]; OOS["oos_returns(VectorEngine)"]
    end
    subgraph PORT["组合/风控层(Citadel 式 pod book)"]
        ALLOC["allocate:两层风控(回撤止损+relock)+按夏普分配+去相关+每pod/全书封顶"]
        FR["beta_hedge:因子中和"]; GB["gate_book:整书过统计闸门"]; RC["reconcile:实盘对账"]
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
    EXP --> VEC --> BS
    EXP --> COST
    STR --> VEC & NAU --> BS
    STR -.strategy_signal_fn / portfolio_signal_fn.-> EXP
    FAC -.极少用.-> STR
    DS --> BS
    FUN --> Q
    CLI --> ROUT --> RISK
    CLI --> ALLOC
    FR --> ALLOC --> GB --> EXP
    ALLOC -.上线后.-> RC
```

> **组合/风控层**(`quant.portfolio.allocation` / `factor_risk` + `quant.experiment.book` / `reconcile`)是后来按 Citadel 多 pod 平台方法论补的一整层:把很多独立 sleeve 拼成一本书(中央两层风控 + 动态资金 + 去相关 + 封顶),再让**整本书**过同一套统计闸门,上线后用 `reconcile` 盯 alpha 衰减。零基础讲解见 [多策略平台(pod 机制)](../concepts/citadel-multi-pod-platform.md);工程细节 + 设计图 + API/类定义见 [Pod book](citadel-pod-book.md);蓝图见 [Citadel 式框架 PRD](citadel-framework-prd.md)。

## seam 健康地图(本剖析的核心结论)

> **更新(自主迭代后)**:下表的几条摩擦缝已被一轮 TDD 实现修掉,标 🔧 的是后来补上的。详见 [优化/高级架构](advanced.md) 的"已实现"标注。

| 缝 | 文件 | 适配器数 | 深度 | 删除测试 | 诊断 |
|---|---|---|---|---|---|
| `DataSource` | `data/base.py` | 4(yf/yahoo/ccxt/alpaca) | 深 | 集中 | ✅ 真缝,健康 |
| `BarStore` (Protocol) | `data/storage/base.py` | 3(duckdb/csv/parquet) | 深 | 集中 | ✅ 真缝,结构化类型用得漂亮 |
| `FundamentalSource` | `data/fundamentals/base.py` | 1(EDGAR) | 深 | 集中 | 🟡 假想缝(就 1 个适配器),但底座对 |
| `BacktestEngine` 🔧 | `backtest/engine.py` | 2(VectorEngine + 注入式) | 深 | 集中 | ✅ **已抽出**:`_oos_returns` → `VectorEngine`,run_experiment 可换引擎 |
| `PortfolioConstructor` 🔧 | `experiment/harness.py` `construct` 钩子 | 多(vol_target/turnover_blend/sizing…) | 深 | 集中 | ✅ **已接线**:构造器与 signal 复合,截断闸门自动验因果 |
| `Feature` 🔧 | `alpha/features.py` | 多(cs_zscore/rank/neutralize/winsorize/lag) | 深 | 集中 | ✅ **已建**:把手搓的横截面特征工程集中,取代浅 `Factor` |
| `CostModel`(隐式) | `backtest/costs.py` | 2(flat/realistic) | 深 | 集中 | 🟡 是真缝,但仍藏在 `fee_bps: float\|DataFrame`(故意不提拔,见 advanced 候选 3) |
| `registry` 🔧 | `data/registry.py` | 已接入 `ingest` | — | 集中 | ✅ **已接线**:`default_source_for` 走注册表,孤儿消除 |
| `Strategy` | `strategy/base.py` + `strategy/adapter.py` 🔧 | 多(12 个策略) | 中 | 集中 | ✅ **两个世界已桥接**:`strategy_signal_fn` 把单标的策略编译成横截面 SignalFn,legacy 策略也能过 4 道闸门 |
| `Factor` | `alpha/base.py` | ~1 | **浅** | **只是挪走** | ⏳ 仍在,但新研究改用深 `Feature` 模块;`Factor` 可后续退役 |
| 中央风控/资金分配 🔧 | `portfolio/allocation.py` | 1 层(pod book) | 深 | 集中 | ✅ **新增一层**:每 pod 回撤止损(relock 换 pod)+ 按夏普分配 + 去相关 + 每 pod/全书封顶,纯因果、输出可直接过闸门 |
| 书级闸门 + 对账 🔧 | `experiment/book.py` `experiment/reconcile.py` | — | 深 | 集中 | ✅ **新增**:`gate_book` 把统计闸门用在整本书、落 ledger;`reconcile` 盯实盘 vs 纸面 alpha 衰减 |

## 三个最大的摩擦(详见 [优化/高级架构](advanced.md))

1. **两个互不相通的世界**:`Strategy.signals→引擎`(单标的、entries/exits)和 `run_experiment(signal_fn: 面板→权重)`(横截面、闸门)**不共享任何东西** —— harness 只 import 了 `compute_metrics`,自己写了个 `_oos_returns` mini 回测,绕过了 Strategy/Factor/引擎。**本会话 10 个实验全走研究层,官方的 Strategy/引擎缝在研究里是死的。**
2. **`Factor` 是浅模块**:研究信号在脚本里反复手搓 z-score/rank/中性化 —— 真正该有一个深的 **Feature/Signal** 模块把这块复杂度集中,却没有。
3. **`registry` 孤儿 + `default_source_for` 硬编码**:缝建了一半没接上。

> **进展(自主迭代后)**:#2 的 `Factor` 浅模块已由深 `Feature` 模块(`alpha/features.py`)解决;#3 的 `registry` 孤儿已接进 `ingest`;**#1 的"两个世界"已桥接** —— `_oos_returns` 抽成 `BacktestEngine` 缝(`backtest/engine.py`),且 `strategy/adapter.py` 的 `strategy_signal_fn` 把单标的 `Strategy` 编译成横截面 `SignalFn`,legacy 策略(如 bb_reversion)也能穿过 chokepoint 的 4 道闸门。新增能力还包括 `portfolio/`(协方差/构造/sizing)、`model/`(IC 加权/ridge 组合)、`backtest/report.py`(freqtrade 风格报表)、`experiment/search.py`(带 DSR 纪律的参数搜索)。全程 TDD,mypy/ruff 0。

下一页:[当前架构与数据流](data-flow.md) —— 把这两个世界的真实数据流画清楚。
