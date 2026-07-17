# 给工程师

框架 = 主流库上的薄胶水,一切挂在**四条 ABC 缝**上;换实现不动上层。这一轨讲怎么搭的、怎么扩展、怎么测。

## 五层 + 一个 chokepoint

```mermaid
flowchart TD
    CLI["接口层: CLI / Web 控制台(React+FastAPI) / Streamlit(legacy) / Prefect / scout"]
    EXP["研究层: run_experiment 闸门 + ledger(chokepoint)"]
    SIG["信号层: Strategy(单标的) / PortfolioStrategy(横截面) / Factor"]
    BT["回测层: VectorEngine(研究闸) + NautilusEngine(执行闸)"]
    PORT["组合/风控层: 协方差/因子风险模型/BL/风险预算 + Pod book"]
    DATA["数据层: DataSource → BarStore → load_bars(cache-first) + audit"]
    EXEC["执行层: BrokerRouter → Paper/Alpaca/CCXT + RiskManager"]
    CLI --> EXP --> BT --> DATA
    CLI --> SIG --> BT
    SIG -. adapter .-> EXP
    PORT --> EXP
    CLI --> EXEC --> DATA
```

数据层最深最健康;研究层是所有真实工作汇聚的 chokepoint。深入:[设计哲学与 seam 地图](../architecture/index.md) · [当前架构与数据流](../architecture/data-flow.md)。

## 四大扩展缝(加一个 = 写一个子类)

| 缝(ABC/Protocol) | 文件 | 契约 | 加一个新的… |
|---|---|---|---|
| `DataSource` | `data/base.py` | `fetch_bars(symbol,start,end,tf) -> [ts,o,h,l,c,v]`,UTC 升序 | 数据商(Polygon/Tushare):见 `NpzMatrixSource` / `CNStockSource` 范式 |
| `BarStore`(Protocol) | `data/storage/base.py` | `coverage / read_bars / write_bars` | 存储后端;已有 DuckDB/CSV/Parquet 三个 |
| `Strategy` | `strategy/base.py` | `signals(bars) -> Signal(long/short entries/exits)` | 单标的择时逻辑 |
| `PortfolioStrategy` | `strategy/portfolio_base.py` | `target_weights(close) -> 权重(行和∈[0,1]、因果)` | 横截面/多资产逻辑 |
| `Factor` | `alpha/base.py` | 从 bars 算一列 | 单个 alpha 信号(新研究多用更深的 `alpha/features.py`) |
| `BaseBroker` | `broker/base.py` | `submit / cancel / positions / account` | 交易场所(IBKR/DEX) |
| `BacktestEngine` | `backtest/engine.py` | `oos_returns(...)` | 回测力学(`VectorEngine` 是默认) |

**Symbol 是万能钥匙**:`Symbol(market,kind,code)` 从 `us.stock.AAPL` / `crypto.spot.BTC/USDT` 解析,每层按 `market` 前缀分派(`BrokerRouter.for_symbol` / `default_source_for`)。加市场 = 加 `config/markets/<m>.yaml` + 一个前缀,策略/回测零改动。逐缝剖析:[扩展点](../architecture/seams.md)。

## 模块参考

| 包 | 职责 | 入口 |
|---|---|---|
| `data/` | 取数 + 存储 + 质量 + 面板 | `load_bars` · `audit_bars` · `UniversePanel` · `cn_panel` · `NpzMatrixSource` |
| `alpha/` | 因子 + 特征工程 + **公开因子库** | `features.py`(cs_zscore/rank/neutralize)· `operators.py`(ts_rank/decay_linear 等因果原语)· `systematic.py`(Alpha158 式 64 特征)· `library.py`(**全量 Alpha101+GTJA191 via ta_cn,FactorSpec 带来源/许可 tag**)· `cross_section.py` |
| `strategy/` | 两族策略 + 出场管理 | `Strategy` / `PortfolioStrategy` · `strategy/exits.py`(ROI/止损/移动)· `strategy/adapter.py`(编译进研究闸) |
| `backtest/` | 引擎 + 成本 + 指标 | `VectorEngine` · `NautilusEngine` · `costs.py` · `metrics.py` · `report.py` |
| `experiment/` | 闸门 + 账本 + 双闸漏斗 | `run_experiment` · `gates.py` · `stats.py` · `splits.py`(CPCV)· `overfitting.py`(PBO)· `capacity.py`(容量/衰减)· `promote()` |
| `portfolio/` | 协方差 + 构建 + 因子风险 | `covariance.py` · `construction.py` · `factor_risk.py` · `allocation.py` |
| `risk/` | 因子风险模型 + 中性化 + 归因(Citadel F1–F5) | `factor_model.py`(BARRA 式 `r=Bf+e`)· `neutralize.py`(`construct=` 钩子)· `attribution.py`(factor-vs-specific PnL)· `optimize.py`(风险模型约束优化)· `transient.py`(新驱动检测);`quant factor-report` 在本地基线缓存无网络跑通 |
| `macro/` | 宏观指标 + 降险 overlay | `indicators.py` · `overlay.py` |
| `broker/` `execution/` | 券商路由 + 风控 | `BrokerRouter` · `RiskManager` · `protections.py` |
| `core/` | Symbol / 类型 / 日历 / 市场结构 | `symbols.py` · `types.py` · `clock.py` · `market_structure.py` |

## 双引擎(true AND true)

两个引擎按分工拆,不是冗余:

| | `VectorEngine` | `NautilusEngine` |
|---|---|---|
| 问题 | edge 统计上真不真 | 扛不扛得住真实成交 |
| 力学 | 向量化 purged/embargo OOS + 闸门 | 事件驱动、真实撮合/滑点/佣金 |
| 独有 | purged-CV / DSR / PBO(全仓差异化) | 真实 fills/commission |
| 日内 | `session_aware=True` 掩盖隔夜跳空 | `prob_slippage` / `commission_bps` |

`quant.experiment.promote()` 把漏斗写成代码:research 通过者才付费过 e2e,`confirmed = research AND execution`。选引擎:`engine_for("research"|"e2e")`。设计:[引擎收敛(当前架构与数据流)](../architecture/data-flow.md)。

## Pod book(Citadel 式中央风控)

`portfolio/allocation.py` + `experiment/book.py`:把 N 条独立 sleeve 拼成一本书——中央两层风控(每 pod 回撤止损 + relock 换 pod)、按夏普分配、去相关、每 pod/全书封顶,再让**整本书**过同一套统计闸门,上线后 `reconcile` 盯 alpha 衰减。工程细节 + 设计图 + API/类定义:[Pod book](../architecture/citadel-pod-book.md) · [研究纪律 + 资金分配](../architecture/citadel-research-and-sizing.md) · [框架蓝图 PRD](../architecture/citadel-framework-prd.md)。

## 测试架构

测**缝的契约**一次(参数化一致性),不给每个实现写 bespoke:

- `tests/strategy/test_portfolio_strategy_contract.py` —— 每个 `PortfolioStrategy` 过 `target_weights()`:对齐 / long-only / 有限 / 杠杆有界 / **因果(截断不变性抓前瞻)**
- `tests/strategy/test_strategy_contract.py` —— 每个 `Strategy` 过 `signals()`:布尔 / 对齐 / 因果
- `tests/broker/test_broker_adapters.py` —— CCXT/Alpaca 的 Order↔vendor 翻译(mock,不碰网络)
- `tests/experiment/test_promotion.py` —— 双闸漏斗;e2e 测试按 `[nautilus]` 装否 skip

覆盖 91%、1000+ 测试、mypy 严格、ruff 兼格式化器。加新策略/券商进 parametrize 列表即自动被覆盖,任一策略的前瞻 bug 当场挂测试。

## 对照 & 高级

[和主流框架的差异](../architecture/vs-mainstream.md) · [风险层(因子风险模型/中性化/归因)](../architecture/risk-layer.md) · [借鉴 freqtrade 的回测设计](../architecture/borrowing-from-freqtrade.md) · [freqtrade 全架构对照(逐子系统)](../architecture/freqtrade-full-comparison.md) · [优化/高级架构](../architecture/advanced.md) · [Web 研究台 B/C 选型标杆](web-console-benchmarks.md) · [TODO 接续清单](../architecture/citadel-framework-todo.md)
