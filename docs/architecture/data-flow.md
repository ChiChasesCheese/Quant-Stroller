# 当前架构与数据流

> 精确版。每个箭头都对应真实代码;签名直接抄自源文件。重点:**这个仓库里其实有两套并行的数据流,它们几乎不相交。** 看清这一点是理解后面所有优化的前提。

## 通用键:Symbol

一切以 `Symbol(market, kind, code)` 为键(`core/symbols.py`),从 `<market>.<kind>.<code>` 字符串解析:`us.stock.AAPL`、`crypto.spot.BTC/USDT`。每一层都按 `symbol.market` 前缀分派 —— `BrokerRouter.for_symbol()` 选 broker,`ingest.default_source_for()` 选 DataSource。**这是整个系统的"主键",是少数贯穿所有层的好抽象。**

## 四个 ABC(verified 签名)

```python
# data/base.py
class DataSource(ABC):
    @abstractmethod
    def fetch_bars(self, symbol, start, end, timeframe) -> pd.DataFrame  # [ts,open,high,low,close,volume]

# alpha/base.py
class Factor(ABC):
    @abstractmethod
    def compute(self, bars: pd.DataFrame) -> pd.Series        # 一列因子

# strategy/base.py
class Strategy(ABC):
    @abstractmethod
    def signals(self, bars: pd.DataFrame) -> Signal           # long_entries / long_exits(单标的!)

# broker/base.py
class BaseBroker(ABC):
    @abstractmethod
    def submit(self, order) -> Order; def positions() -> list[Position]; def account() -> Account
```

注意 `Strategy.signals` 的形状:**输入一个标的的 bars,输出 entries/exits**。这是**单标的、事件式**的契约 —— 跟横截面研究(一篮子标的 → 权重矩阵)是**两种完全不同的形状**。这就是"两个世界"的根源。

## 世界 A:Strategy → 引擎(单标的,官方路径)

```mermaid
flowchart LR
    BARS["bars(单标的 OHLCV)"] --> STR["Strategy.signals(bars)<br/>→ long_entries/long_exits"]
    STR --> NE["NautilusEngine.run(bars, strategy, symbol=…)<br/>(engine_for('e2e'))"]
    NE --> RES["BacktestResult<br/>.equity / .summary()"]
    BS["BarStore.read_bars"] --> BARS
```

- `NautilusEngine.run(self, bars, strategy: Strategy, *, symbol=…)` —— 事件驱动(NautilusTrader),把信号过真实撮合/滑点/佣金,逐笔 fills 重建 MTM 权益。`quant backtest` 与仪表盘默认走它(缺 `[nautilus]` extra 时报安装指引)。
- 引擎选择只有一个入口:`engine_for("e2e")` → `NautilusEngine`(执行保真);`engine_for("research")` → `VectorEngine`(向量化 + 闸门,见世界 B)。
- **正典只剩两个引擎**:`VectorEngine` 与 `NautilusEngine`。VBTEngine / BTEngine / GridEngine / PortfolioEngine / IntradaySessionEngine **已退役**,`vectorbt` / `backtrader` 也从依赖里移除(见 `engine-consolidation-design.md`)。
- 适用:单标的择时策略(如 `bb_reversion`、`dual_momentum`)。

## 世界 B:run_experiment 闸门(横截面,研究路径)

```mermaid
flowchart TD
    BUNDLE["bundle = {'close': 面板, 'roe': 面板, ...}<br/>(dates × tickers)"] --> SIG["signal_fn(bundle) → weights(dates×tickers)"]
    SIG --> G1["truncation_invariance_gate<br/>(机械抓前瞻)"]
    BUNDLE --> G2["data_quality_gate<br/>(|return|>100% 拒)"]
    SIG --> OOS["_oos_returns<br/>(harness 自带的 mini 回测<br/>5-fold purged/embargo + 成本)"]
    OOS --> DSR["deflated_sharpe_gate<br/>(多重检验 haircut)"]
    OOS --> CROWD["crowding_warn(family, ledger)"]
    DSR & G1 & G2 & CROWD --> V["verdict PASS/REJECT"]
    V --> LEDGER["ledger.record(parquet)<br/>跨运行记忆"]
```

- 入口:`run_experiment(signal_fn, bundle, *, family, lookback, holding, n_trials, ledger_root, fee_bps=5.0, n_folds=5)`。
- `signal_fn: Callable[[dict[str,DataFrame]], DataFrame]` —— **横截面、权重**(多正空负)。
- **关键事实**:`harness.py` 只 `from quant.backtest.metrics import compute_metrics`。它**不 import** `Strategy`、`Factor`、`NautilusEngine`。它自己写了 `_oos_returns`(一个内嵌的、按权重×收益−换手×成本 的 mini 回测,即 `VectorEngine` 的研究路径)。
- 四道闸门:`truncation_invariance` / `data_quality` / `deflated_sharpe` / `crowding_warn`(`gates.py` verified)。

## 数据层:cache-first(两个世界共享的唯一地基)

```mermaid
flowchart LR
    REQ["load_bars(sym, start, end)"] --> COV["store.coverage()<br/>已有哪段?"]
    COV -->|缺头/尾| FETCH["DataSource.fetch_bars(缺口)"]
    FETCH --> WRITE["store.write_bars"]
    COV -->|命中| READ["store.read_bars"]
    WRITE --> READ --> OUT["完整 bars"]
    AUDIT["audit_bars(df)<br/>schema/OHLC/PIT/staleness"] -.gate.- OUT
```

- `load_bars`(`data/ingest.py`)只补缺口,重复回测复用持久化数据。
- `BarStore` 是 **Protocol(结构化类型)**:`coverage / read_bars / write_bars`,3 个后端(DuckDB/CSV/Parquet)都满足,无需继承。
- 基本面是并行的 typed family:`FundamentalSource`(EDGAR)→ `FundamentalStore` → `pit.as_of_panel`(filed_date 对齐)→ 进 bundle。

## 执行层(存在但未接成实盘环)

`BrokerRouter.for_symbol(symbol) → BaseBroker`(按 market 分派 Paper/Alpaca/CCXT),`RiskManager.check(order, account, mark_price) → RiskCheck`(黑名单 + 仅 BUY 侧的总敞口上限)。**但没有 `while True` 实盘循环** —— `scheduler/flows/daily.py` 是个 Prefect flow,执行层目前是"搭好了零件,没接成实时引擎"。详见 [和主流框架的差异](vs-mainstream.md)。

## 两个世界为什么不相交(一图说清)

```mermaid
flowchart TB
    subgraph A["世界 A:择时(单标的)"]
        SA["Strategy.signals(bars)"] --> EA["NautilusEngine(e2e)"] --> RA["BacktestResult"]
    end
    subgraph B["世界 B:研究(横截面)"]
        SB["signal_fn(bundle)→权重"] --> EB["_oos_returns + 4 闸门"] --> RB["verdict + ledger"]
    end
    DATA["数据层(共享)"] --> A & B
    A -. "不共享信号契约 / 不共享回测引擎" .- B
```

- **契约形状不同**:A 是 `bars→entries/exits`(单标的),B 是 `面板→权重`(横截面)。
- **回测不同**:A 用 `NautilusEngine`(执行保真,`engine_for("e2e")`);B 用 harness 自带的 `_oos_returns`(即 `VectorEngine` 的研究路径)。
- **闸门只在 B**:反前瞻 / DSR / ledger 全在研究层;择时引擎裸奔。

> **更新(自主迭代后):两个世界已桥接。** `backtest/engine.py` 把世界 B 的 `_oos_returns` 抽成可换的 `BacktestEngine` 缝;`strategy/adapter.py` 的 `strategy_signal_fn(strategy, bars, code=...)` 把世界 A 的单标的 `Strategy`(entries/exits)编译成世界 B 的横截面 `SignalFn`(1 列权重面板,截断时因果重算)—— 于是 legacy 单标的策略也能穿过 chokepoint 的 4 道闸门。上面"不相交"的图是改造前的诊断,保留作为推理记录。

这曾是下一步优化的靶心 —— 见 [优化/高级架构](advanced.md)(候选 1 已实现)。先看 [扩展点逐个剖析](seams.md) 把每条缝的深浅讲透。
