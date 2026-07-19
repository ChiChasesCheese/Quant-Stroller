# 3 · 扩展缝(ABC)逐个剖析

> 用设计词汇(深度 / 删除测试 / 适配器)把每条缝拆开看。对程序员最有用的一页:**怎么判断一个抽象是好是坏。** 规则就两条 —— ① 接口比实现简单很多吗(深)? ② 有没有 ≥2 个真实适配器(真缝 vs 假想缝)?

![four-seams](../diagrams/four-seams.drawio)

## ✅ `DataSource` —— 教科书级的深缝

```python
class DataSource(ABC):
    @abstractmethod
    def fetch_bars(self, symbol, start, end, timeframe) -> pd.DataFrame
```

- **接口**:一个方法,固定列 `[ts,open,high,low,close,volume]`、UTC 排序。
- **背后藏的复杂度**:`YahooChartSource` 直打 v8 chart 端点、处理复权(`adjclose/close` 比例)、把日线 floor 到 UTC 午夜让它和 `YFinanceSource` 键一致;`CCXTSource` 处理分页去重。**接口 1 行,实现几十行 —— 高杠杆。**
- **适配器**:6 个(yfinance / yahoo-chart / ccxt / eodhd-eod / eodhd-intraday / cn-stock)。**真缝。**
- **删除测试**:删掉它,选源逻辑会散落到每个调用点 → **复杂度被集中,好抽象。**

## ✅ `BarStore` —— 用 Protocol(结构化类型)而非继承

```python
class BarStore(Protocol):                       # 注意:Protocol,不是 ABC
    def coverage(self, symbol, timeframe) -> ...: ...
    def read_bars(self, symbol, timeframe, start, end) -> pd.DataFrame: ...
    def write_bars(self, symbol, timeframe, df) -> int: ...
```

- **为什么 Protocol 比 ABC 好(这里)**:三个后端(DuckDB / CSV / Parquet)不需要共享基类、不需要 `import` 这个文件就能满足契约 —— **鸭子类型 + 静态检查**。新后端只要长得对就行,零耦合。
- **深度**:`load_bars` 的 cache-first 补洞逻辑全靠这三个方法,接口窄、杠杆高。
- **适配器**:3 个。**真缝。** 这是全仓库设计得最漂亮的一条缝。

## 🟡 `FundamentalSource` —— 对的底座,暂时的假想缝

```python
class FundamentalSource(ABC):
    @abstractmethod
    def fetch(self, tickers, concepts, start, end) -> pd.DataFrame   # 规范长表 RECORD_COLS
```

- **深**:`EdgarFundamentalSource` 背后是 companyfacts JSON 解析、保留 as-reported 多版本、per-filing filed_date(PIT 命门)、404 跳过、增量。接口就一个 `fetch`。
- **但只有 1 个适配器(EDGAR)** → 按"真缝 vs 假想缝"规则,这是**假想缝**:抽象是对的,但还没被第二个实现验证过。等接入第二个源(OpenBB / 付费预期)才会变成真缝。**这是健康的"提前留缝",不是坏事 —— 只是要诚实标注。**
- 配套的 `pit.as_of_panel`(filed_date 对齐)、`select_duration`(流量概念选时长)、`first_announced`(PEAD 用首次公布)是真正深的部分。

## 🟡 `CostModel` —— 是真缝,但还没成型(藏在一个联合类型里)

我们刚建了 `backtest/costs.py`(Corwin-Schultz 价差 + 平方根冲击),`run_experiment` 的 `fee_bps: float | DataFrame` 同时吃常数和面板。

- **事实上已经是 2 个适配器**:flat(float)和 realistic(面板)→ **够格成真缝。**
- **但还没抽成显式 ABC**:现在靠 `isinstance(fee, pd.DataFrame)` 在 harness 里分叉。**这是个"该提拔的隐式缝"** —— 详见 [优化/高级架构](advanced.md) 里把它显式化成 `CostModel.cost(weights_change, bars) -> Series`。

## ⚠️ `Strategy` —— 健康的缝,但研究层把它架空了

```python
class Strategy(ABC):
    @abstractmethod
    def signals(self, bars: pd.DataFrame) -> Signal   # 单标的 → entries/exits
```

- 本身没问题:12 个策略实现,`NautilusEngine`(`engine_for("e2e")`)消费它。**单标的择时这条线是健康的。**
- **问题在生态位**:本会话所有真实研究(横截面因子、OHLCV 信号、基本面)**没有一个走 `Strategy`** —— 它们走 `run_experiment(signal_fn)`。所以官方的"策略缝"在最活跃的研究流里是**死的**。一个框架有两个"策略契约",其中一个不被主战场使用,是结构性摩擦。

## ❌ `Factor` —— 浅模块,删除测试不通过

```python
class Factor(ABC):
    @abstractmethod
    def compute(self, bars: pd.DataFrame) -> pd.Series
```

- **接口 ≈ 实现**:它几乎只是"给一个函数包个类",没藏住任何复杂度 → **浅。**
- **删除测试**:删掉 `Factor`,复杂度不会被集中 —— 因为真正的特征复杂度(z-score、横截面 rank、中性化、时长选择)**根本不在 `Factor` 里**,而是散在 `research/*.py` 每个脚本里反复手搓(`signal_composite.py` 的 `zscore()`、各 agent 脚本各写一份)。所以删掉它只是"挪走一个没用的壳"。
- **诊断**:`Factor` 占了"特征"这个生态位却没干活;真正该有的是一个把横截面特征工程集中起来的**深 Feature 模块**。见 [优化/高级架构](advanced.md)。

## ❌ `registry` —— 孤儿缝(建了一半)

```python
# data/registry.py:register(market, mode, factory) / source_for(market, mode)
```

- `grep` 确认:**0 个调用者**。`ingest.default_source_for` 还是硬编码 if/else。
- **删除测试**:删掉它,**什么都不会发生** —— 它不在任何数据流里。这是 fundamentals 那轮顺手建的缝,没接上。
- **诊断**:不是坏设计,是**未完成的接线**。要么接进 `ingest`(把硬编码 if/else 换掉),要么删掉。留着是噪音。

## 总结:好缝的画像

对照看:`DataSource`/`BarStore` 是"接口窄、实现深、多适配器、删了集中复杂度";`Factor`/`registry` 是"接口≈实现、没适配器、删了无感"。**判断一个抽象值不值,永远问这两句:接口比实现简单吗?有没有第二个真实现?**

下一页:[和主流框架的差异](vs-mainstream.md) —— 把这些缝放到 zipline/qlib/LEAN 的坐标系里看我们缺什么、强什么。
