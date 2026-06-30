# 当前架构与数据流

> 精确版。每个箭头都对应真实代码;签名直接抄自源文件。重点:**这个仓库曾有两套并行的数据流;它们现在已被 adapter 桥接成同一条研究主干。** 看清这一点是理解后面所有优化的前提。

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

注意 `Strategy.signals` 的形状:**输入一个标的的 bars,输出 entries/exits**。这是**单标的、事件式**的契约 —— 跟横截面研究(一篮子标的 → 权重矩阵)是**两种完全不同的形状**。这就是"两个世界"的根源(下文说明它们如何被桥接)。

## 世界 A:Strategy → 引擎(单标的择时)

```mermaid
flowchart LR
    BARS["bars(单标的 OHLCV)"] --> STR["Strategy.signals(bars)<br/>→ long_entries/long_exits"]
    STR --> NE["NautilusEngine.run(bars, strategy, symbol)<br/>(e2e:真实撮合/滑点/佣金)"]
    STR --> ADP["strategy_signal_fn<br/>→ run_experiment(研究闸门)"]
    NE --> RES["BacktestResult<br/>.equity / .summary()"]
    BS["BarStore.read_bars"] --> BARS
```

- `NautilusEngine.run(self, bars, strategy: Strategy, symbol=...)` —— 事件驱动(NautilusTrader),真实撮合/滑点/佣金,是**执行保真 e2e 闸**(可选 `[nautilus]` extra)。
- `strategy_signal_fn(strategy, bars, code=...)`(`strategy/adapter.py`)把单标的 `Strategy` 编译成横截面 `SignalFn`(截断时因果重算),于是择时策略也能穿过世界 B 的研究闸门。
- 适用:单标的择时策略(如 `bb_reversion`、`dual_momentum`)—— 既能走 NautilusEngine e2e,又能经 adapter 走 run_experiment 研究闸。
- 历史:`VBTEngine` / `BTEngine` / `GridEngine` / `PortfolioEngine` / `IntradaySessionEngine` 已在引擎收敛中退役并物理删除(`vectorbt`/`backtrader` 也从依赖移除),见 `engine-consolidation-design.md`。

## 世界 B:run_experiment 闸门(横截面,研究路径)

```mermaid
flowchart TD
    BUNDLE["bundle = {'close': 面板, 'roe': 面板, ...}<br/>(dates × tickers)"] --> SIG["signal_fn(bundle) → weights(dates×tickers)"]
    SIG --> G1["truncation_invariance_gate<br/>(机械抓前瞻)"]
    BUNDLE --> G2["data_quality_gate<br/>(|return|>100% 拒)"]
    SIG --> OOS["VectorEngine.oos_returns<br/>(BacktestEngine 缝后的向量化回测<br/>5-fold purged/embargo + 成本)"]
    OOS --> DSR["deflated_sharpe_gate<br/>(多重检验 haircut)"]
    OOS --> CROWD["crowding_warn(family, ledger)"]
    DSR & G1 & G2 --> TM["trade_mode_gate<br/>(market= 时:禁空市场拦做空)"]
    TM --> V["verdict PASS/REJECT"]
    V --> LEDGER["ledger.record(parquet)<br/>跨运行记忆"]
```

- 入口:`run_experiment(signal_fn, bundle, *, family, lookback, holding, n_trials, ledger_root, fee_bps=5.0, n_folds=5, market=None, construct=None, ...)`。
- `signal_fn: Callable[[dict[str,DataFrame]], DataFrame]` —— **横截面、权重**(多正空负)。
- **关键事实**:`harness.py` 只 `from quant.backtest.metrics import compute_metrics`,**不 import** `Strategy`、`Factor` 或任何执行引擎。回测力学由 `BacktestEngine` 缝后的 `VectorEngine.oos_returns`(原内嵌的 `_oos_returns` 抽出为可换 adapter)提供。
- 闸门:`truncation_invariance` / `data_quality` / `deflated_sharpe` / `crowding_warn`,以及命名 `market=` 时的 `trade_mode`(禁空市场提前 FAIL 做空信号)。`market=` 还是市场结构的**单一真相**:它驱动年化、`trade_mode` 闸,并在无自定义 `construct` 时自动施加无做空 / 涨跌停 enforcement。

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

## 两个世界为什么曾不相交,以及如何被桥接

```mermaid
flowchart TB
    subgraph A["世界 A:择时(单标的)"]
        SA["Strategy.signals(bars)"] --> EA["NautilusEngine(e2e)"] --> RA["BacktestResult"]
    end
    subgraph B["世界 B:研究(横截面)"]
        SB["signal_fn(bundle)→权重"] --> EB["VectorEngine.oos_returns + 闸门"] --> RB["verdict + ledger"]
    end
    DATA["数据层(共享)"] --> A & B
    A -- "strategy_signal_fn / portfolio_signal_fn(adapter)" --> B
```

- **契约形状不同**:A 是 `bars→entries/exits`(单标的);B 是 `面板→权重`(横截面)。
- **回测分工不同(不冗余)**:A 用 `NautilusEngine`(e2e 执行保真,真实成交);B 用 `VectorEngine.oos_returns`(向量化研究闸,purged-CV / DSR)。一个策略"两闸都过"才算 confirmed(`quant.experiment.promote`)。
- **桥接**:`strategy/adapter.py` 的 `strategy_signal_fn`(单标的 `Strategy`)和 `portfolio_signal_fn`(多资产 `PortfolioStrategy`)都把策略编译成世界 B 的 `SignalFn`,截断时因果重算 —— 于是两类 legacy 策略都能穿过 chokepoint 的闸门。

> **沿革**:`backtest/engine.py` 把世界 B 的回测力学抽成可换的 `BacktestEngine` 缝(`VectorEngine` 是默认实现,原 `_oos_returns`);`strategy/adapter.py` 把世界 A 的两种策略契约编译进世界 B。引擎也已收敛 —— VBT/BT/Grid/Portfolio/IntradaySession 等退役,只剩 `VectorEngine`(研究闸,`session_aware=True` 日内)+ `NautilusEngine`(e2e 闸)。

先看 [扩展点逐个剖析](seams.md) 把每条缝的深浅讲透,或 [优化/高级架构](advanced.md)。
