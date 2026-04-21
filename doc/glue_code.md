# 胶水代码清单

"胶水" = 我们自己写的、把多个三方库串起来的薄层。凡是三方库本身能干的事,我们都不写。

## Data 层 (`src/quant/data/`)

| 文件 | 胶水内容 | 被哪个三方库包着 |
|---|---|---|
| `base.py` | `DataSource` ABC | —— |
| `sources/yfinance_src.py` | 把 `yf.download` 多级列头压平、列名小写、时区统一 UTC | yfinance |
| `sources/ccxt_src.py` | 分页循环 `fetch_ohlcv`、去重、reshape 成 OHLCV | ccxt |
| `sources/alpaca_src.py` | 把 `alpaca-py` 的 BarSet 转成我们规定的 DataFrame | alpaca-py |
| `storage/duckdb_store.py` | 建表、upsert、按 `(market,kind,code,timeframe)` 查询 | duckdb |
| `storage/parquet_store.py` | 分区写(market/kind/code/timeframe) | pyarrow |
| `ingest.py` | `default_source_for(symbol)` 工厂 + `ingest()` 落盘 | —— |

契约:`fetch_bars(symbol, start, end, timeframe) -> DataFrame[ts, open, high, low, close, volume]`,`ts` 带 UTC 时区,去重,按时间排序。

## Core 层 (`src/quant/core/`)

| 文件 | 胶水内容 |
|---|---|
| `symbols.py` | `Symbol(market, kind, code)` dataclass + `Symbol.parse()` |
| `types.py` | `Bar / Tick / Order / Position / Account` Pydantic 模型 |
| `clock.py` | 把 `exchange-calendars` 包一层,区分 24x7(crypto)和交易所日历 |
| `events.py` | `MarketEvent / SignalEvent / OrderEvent / FillEvent` dataclass |

## Alpha 层 (`src/quant/alpha/`)

| 文件 | 胶水内容 |
|---|---|
| `base.py` | `Factor` ABC(`compute(bars) -> Series`) |
| `price_vol.py` | Momentum / Reversal / Volatility(薄包装) |
| `qlib_adapter.py` | 占位,接 Qlib 的 Alpha158/360 因子 |

## Strategy 层 (`src/quant/strategy/`)

| 文件 | 胶水内容 |
|---|---|
| `base.py` | `Strategy` ABC:`generate_signals(bars) -> DataFrame[entries, exits]` |
| `sma_crossover.py` | 双 SMA 交叉 demo |
| `cross_sectional.py` | 多因子打分截面选股骨架 |

## Backtest 层 (`src/quant/backtest/`)

| 文件 | 胶水内容 | 被哪个三方库包着 |
|---|---|---|
| `vbt_engine.py` | 把信号列灌给 `vectorbt.Portfolio.from_signals` | vectorbt |
| `bt_engine.py` | 定义 `SignalFeed` backtrader data feed,读 `entries/exits` 列 | backtrader |
| `metrics.py` | Sharpe / Sortino / Max Drawdown / CAGR / Calmar | numpy/pandas |

两个引擎对**同一个 Strategy** 都兼容 —— 这是"策略引擎无关"的落脚点。

## Broker 层 (`src/quant/broker/`)

| 文件 | 胶水内容 | 被哪个三方库包着 |
|---|---|---|
| `base.py` | `BaseBroker` ABC:`submit / cancel / positions / account` | —— |
| `paper.py` | 用历史 bar 本地撮合,`set_mark()` 标记价 | —— |
| `alpaca.py` | 把 `alpaca.trading.TradingClient` 包到 ABC 契约 | alpaca-py |
| `ccxt_broker.py` | 用 `ccxt.create_order` 下单,查 balance | ccxt |

## Execution 层 (`src/quant/execution/`)

| 文件 | 胶水内容 |
|---|---|
| `risk.py` | `RiskManager.check(order, account, mark)`:黑名单、单笔敞口、总敞口 |
| `router.py` | `BrokerRouter([brokers]).for_symbol(symbol)`:按 `market_full` 匹配 `supported_markets` |

## Scheduler 层 (`src/quant/scheduler/`)

| 文件 | 胶水内容 |
|---|---|
| `flows/daily.py` | Prefect flow:抓数 → 生成信号 → 发 paper 单 |

## App 层 (`src/quant/app/`)

| 文件 | 胶水内容 |
|---|---|
| `dashboard.py` | Streamlit 面板:持仓、PnL、信号、近 N 根 bar |

## CLI + 配置

| 文件 | 胶水内容 |
|---|---|
| `cli.py` | Click 入口:`ingest / symbols / show / backtest` |
| `config.py` | `Settings(BaseSettings)` + `market_config(market)` yaml 加载 |

## 测试(`tests/`)

| 文件 | 覆盖的胶水 |
|---|---|
| `test_symbols.py` | Symbol 解析 |
| `test_types.py` | Pydantic 模型校验 |
| `test_clock.py` | Clock 24x7 / NYSE 日历 |
| `test_config.py` | Settings + market_config |
| `test_storage.py` | DuckDBStore upsert/查询 |
| `test_source_yfinance.py` | yfinance 胶水 |
| `test_source_ccxt.py` | ccxt 分页/去重 |
| `test_ingest.py` | default_source_for + ingest |
| `test_bt_engine.py` | backtrader 引擎跑通 |
| `test_risk_router.py` | 风控 + 路由边界情况 |
| `test_cli.py` | CLI 端到端 |
| …… | 还有 strategy / alpha 的单元测试 |

共 52 条测试,`uv run pytest` 全绿,~8 秒。
