# 3 · 扩展缝(ABC)逐个剖析

用设计词汇(深度 / 删除测试 / 适配器)拆每条缝。规则两条:① 接口是否远简单过实现(深)? ② 是否 ≥2 个真实适配器(真缝 vs 假想缝)?

入职总览见 [0 · 工程师入职](../engineer/index.md);哲学地图见 [1 · 设计哲学](index.md)。

![four-seams](../diagrams/four-seams.drawio)

## `DataSource` —— 深、真缝

源码:[`src/quant/data/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/base.py)

```python
class DataSource(ABC):
    @abstractmethod
    def fetch_bars(self, symbol, start, end, timeframe) -> pd.DataFrame
```

- **接口**:一方法,列 `[ts,open,high,low,close,volume]`,UTC 排序。
- **深度**:Yahoo v8 复权对齐、CCXT 分页去重、`RawSource` 无静默回落(`RawUnavailableError`)——接口 1 行,实现几十行。
- **适配器**:yahoo-chart / ccxt / eodhd-eod / eodhd-intraday / cn-stock / cn-futures / raw / IB(股票 + forex)/ OpenBB 桥等(`yfinance` 源已于 qs-6yyk.1 作 DUPLICATE 删除)。**真缝。**
- **删除测试**:删掉则选源逻辑散落调用点 → 复杂度被集中。

默认分派:[`data/ingest.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/ingest.py) `default_source_for` ← yaml `data.source` → [`data/registry.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/registry.py)(已接线,非孤儿)。

## `TickLobSource` —— 可选微结构缝(**非 SoT**)

源码:[`src/quant/data/tick/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data/tick) · G5.5 / `qs-1yp.11`

```python
class TickLobSource(ABC):
    is_sot: ClassVar[bool] = False  # always
    def fetch_ticks(self, symbol, start, end) -> pd.DataFrame  # [ts,price,size,side]
    def fetch_lob(self, symbol, start, end) -> pd.DataFrame    # [ts,bid_px,bid_sz,ask_px,ask_sz]
```

- **定位**:与 OHLCV `DataSource` **并行**的 typed family(分笔/盘口),**不是** `raw→bars→panel` 的默认 SoT,也**不进** `ingest._SOURCE_BUILDERS` / 市场 yaml `data.source`。
- **适配器**:`RecordedTickLobSource`(纸面/录制回放:内存 dict 或 `<root>/<symbol>/{ticks,lob}.parquet`)、`HistDataQuoteSource`(HistData FX bid/ask 月度 ZIP,cache-first)。活源(ITCH/交易所 WS)按需再加,不追 kdb。
- **删除测试**:删掉则微结构读者各自发明 schema → 复杂度回散;有缝则 VPIN/Kyle 等(`qs-lcp`)有稳定入口。

## `BarStore` —— Protocol 真缝

源码:[`src/quant/data/storage/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data/storage)

```python
class BarStore(Protocol):
    def coverage(self, symbol, timeframe) -> ...: ...
    def read_bars(self, symbol, timeframe, start, end) -> pd.DataFrame: ...
    def write_bars(self, symbol, timeframe, df) -> int: ...
```

`DuckDBStore` / `CsvBarStore` / `IntradayStore`(日内 parquet)三后端,鸭子类型 + 静态检查(旧 `ParquetStore` 已于 qs-6yyk.1 删除)。`load_bars` cache-first 补洞全靠这三方法(另有 `fetched_envelope` / `record_fetch` 记录请求区间,缺省回落 `coverage`)。

## `FundamentalSource` —— 底座对、适配器仍偏少

源码:[`src/quant/data/fundamentals/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/fundamentals/base.py) · EDGAR:[`edgar.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/fundamentals/edgar.py)

- 深:`EdgarFundamentalSource` 藏 companyfacts / as-reported / filed_date PIT。
- 适配器仍偏少(EDGAR + OpenBB 桥)→ 诚实标「底座真、第二实现仍薄」,不是假功能。
- 配套深点:`pit.as_of_panel` / `first_announced`(PEAD)。

## `CostModel` —— 显式真缝(Protocol)

源码:[`src/quant/backtest/costs.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/backtest/costs.py)

`CostModel.cost(weight_change, bars) -> Series`;适配器 `FlatCost` / `PanelCost` / `ExecutionStyleCost`(包 `ExecutionModel` 的 maker/taker 风格,真能力非重复);`ProfileCost`/`RealisticCost` 已于 qs-6yyk.10 折叠为工厂(`profile_cost` / `PanelCost(realistic_cost_bps(...))`)。
`run_experiment(cost_model=)` 或遗留 `fee_bps=`(经 `as_cost_model` 提拔)。`VectorEngine` 不再
`isinstance` 分叉。HTB/borrow 轴预留(qs-1yp.12)。
## `Strategy` —— 健康;研究主路径另有 `signal_fn`

源码:[`src/quant/strategy/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/strategy/base.py) · 桥:[`adapter.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/strategy/adapter.py)

- 单标的 `signals(bars)→Signal`;`NautilusEngine` 消费。**择时线健康。**
- 横截面研究主路径走 `run_experiment(signal_fn)`(多资产 `PortfolioStrategy` 已随 qs-6yyk.14 迁至 `research/strategies/`);经 `strategy/adapter` 可桥回研究闸(历史「两世界」摩擦已关,见 [1 · 设计哲学](index.md))。

## `Factor` —— 浅壳;新研究走 `features`

源码:[`src/quant/alpha/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/base.py) · 深特征:[`alpha/features.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/features.py)

- `Factor.compute` 接口≈实现 → **浅**;删除测试不通过。
- 横截面变换(`cs_zscore` / `cs_rank` / `neutralize` / `lag`)在 `features`——**现状如此写**,勿再把「浅 Factor」当待建幻想。

## `registry` —— 已接 ingest(勿再当孤儿)

源码:[`src/quant/data/registry.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/registry.py)

`register_default_sources()` 按 `config/markets/*.yaml` 的 `data.source` → `_SOURCE_BUILDERS` 注册;`default_source_for` 查表。历史「0 调用者」已关闭。**禁止**适配器 import-time 自注册进 `registry`(第二套分派)。

## `BaseBroker` —— 真缝

源码:[`src/quant/broker/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/broker/base.py)

Paper / Alpaca / CCXT;`BrokerRouter.for_symbol`。CCXT 精度/最小下单量/限频已对齐(qs-1yp.17);执行成熟度其余差距——执行成熟度对照见 [9 · vs 主流](vs-mainstream.md)、[11 · freqtrade 全对照](freqtrade-full-comparison.md)。

## 总结

| 缝 | 现状一句话 |
|---|---|
| DataSource / BarStore / BaseBroker | 深真缝 |
| TickLobSource | 可选微结构缝;**非 SoT**、不进默认 ingest |
| FundamentalSource | 深、适配器偏少 |
| CostModel | **显式真缝**(Protocol + FlatCost/PanelCost/ExecutionStyleCost + 工厂) |
| Strategy + adapter | 健康;研究主路径可桥 |
| Factor | 浅;用 `features` |
| registry | **已接线** |

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [1 · 设计哲学](index.md) · [0 · 入职](../engineer/index.md) |
| 下游 | [2 · 数据面](data-flow.md) · [4 · 模块图](module-graph.md) |
| 同域 | [12 · 高级架构](advanced.md) · [9 · vs 主流](vs-mainstream.md) |
| ADR / concepts / deep | [ADR-0002 raw/bars/panel](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) · [领域模型](../concepts/domain-model.md) · [数据管线](../deep/data-pipeline.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md) · [实验框架 API](../reference/experiment-framework.md)
- **源码:** [`data/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/base.py) · [`alpha/features.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/alpha/features.py) · [`broker/base.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/broker/base.py) · 契约测 `tests/data/` / `tests/broker/`
- **外部高信号:** 深模块思想(John Ousterhout *A Philosophy of Software Design*)——接口简单、实现可换;与本仓「删除测试」同构
