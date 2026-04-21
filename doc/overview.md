# 仓库总览

## 这是什么

多市场量化平台 —— 以美股 + 加密为起点,未来可扩展到 A 股、链上 DEX、IBKR。

定位:**研究 + 回测 + 实盘**三位一体,但不绑死任何一个一体化框架。
策略:**薄胶水层 + 成熟三方库**。数据用 yfinance/ccxt/alpaca,回测用 backtrader/vectorbt,调度用 prefect,面板用 streamlit,存储用 DuckDB。我们写的只是把它们串起来的接口层。

## 为什么这样分层

主流开源框架(VNPY、Qlib、Zipline)通常把"数据 → 因子 → 回测 → 执行"打包进同一座塔。塔内部件替换成本极高。本仓库反其道而行:**小 ABC + 薄 Adapter**。

四个核心 ABC,每个都是一个扩展点:

| ABC | 位置 | 扩展场景 |
|---|---|---|
| `DataSource` | `src/quant/data/base.py` | 接入新数据源(Polygon、Tushare、链上 Subgraph) |
| `Factor` | `src/quant/alpha/base.py` | 新因子 |
| `Strategy` | `src/quant/strategy/base.py` | 新策略(引擎无关) |
| `BaseBroker` | `src/quant/broker/base.py` | 接入新交易通道(IBKR、QMT、DEX) |

上层(策略、风控、调度、面板)只依赖 ABC,所以**换一层不影响其他层**。

## 分层图

```
┌─────────────────────────────────────────────────────────────┐
│ App         Streamlit Dashboard / Jupyter / CLI              │
├─────────────────────────────────────────────────────────────┤
│ Scheduler   Prefect flow: ingest → signal → order            │
├─────────────────────────────────────────────────────────────┤
│ Execution   RiskManager(黑名单,敞口上限) → BrokerRouter(按市场) │
├─────────────────────────────────────────────────────────────┤
│ Broker      BaseBroker                                        │
│             ├─ PaperBroker   本地撮合                         │
│             ├─ AlpacaBroker  美股 + 加密一套 API              │
│             └─ CCXTBroker    150+ 加密交易所                  │
├─────────────────────────────────────────────────────────────┤
│ Backtest    VBTEngine(vectorbt,扫参) + BTEngine(backtrader)  │
├─────────────────────────────────────────────────────────────┤
│ Strategy    Strategy ABC + SmaCrossover                       │
├─────────────────────────────────────────────────────────────┤
│ Alpha       Factor ABC + 价量因子(+ Qlib 可选)                │
├─────────────────────────────────────────────────────────────┤
│ Data        DataSource ABC                                    │
│             ├─ YFinanceSource(免费美股)                        │
│             ├─ AlpacaDataSource(可选高质量美股)                │
│             └─ CCXTSource(加密)                               │
│             Storage: DuckDB(查询) + Parquet(归档)              │
├─────────────────────────────────────────────────────────────┤
│ Core        Symbol(market,kind,code) + Bar/Order/Position     │
│             + Clock(交易日历) + events                         │
└─────────────────────────────────────────────────────────────┘
```

## 符号空间

所有资产用 `<market>.<kind>.<code>` 字符串标识:

- `us.stock.AAPL`
- `us.stock.MSFT`
- `crypto.spot.BTC/USDT`
- 未来:`cn.stock.000001`、`onchain.eth.UNI`、`us.option.SPY_240119C500`

`Symbol.parse("us.stock.AAPL")` 返回 `Symbol(market="us", kind="stock", code="AAPL")`。
`BrokerRouter` 按 `symbol.market_full`("us.stock" / "crypto.spot")分发到对应 broker。
`market_config("us.stock")` 读 `config/markets/us_stock.yaml`,获得该市场的日历/时段/手续费。

## 数据流

### 回测路径
```
yfinance/ccxt ─fetch_bars→ DataFrame(ts/o/h/l/c/v, UTC)
                                │
                                ▼
                         DuckDBStore.write_bars()
                                │
                                ▼
                    DuckDBStore.read_bars(symbol, "1d")
                                │
                                ▼
                    Strategy.generate_signals(bars)
                                │
                                ▼
                  VBTEngine / BTEngine.run(bars, strat)
                                │
                                ▼
                BacktestResult.summary()  # sharpe/maxdd/cagr
```

### 实盘/Paper 路径
```
Prefect daily flow:
  fetch_latest_bars → generate_signals →
    BrokerRouter.for_symbol(sym).submit(order)
  (RiskManager.check 作为前置守门)
```

## 胶水代码在哪里

我们没有重新实现 pandas、回测引擎、REST 客户端。我们写的"胶水"是**统一不同三方库的入口,让策略代码不知道底下用的是哪一家**。

详细清单见 [glue_code.md](glue_code.md)。

## 测试策略

`tests/` 下 52 个测试,覆盖每一段胶水的契约:

- **不联网**:yfinance / ccxt 用 `unittest.mock.patch` 打桩;Alpaca broker 构造函数测而不调接口。
- **契约级断言**:列名顺序、时区是否带上、分页去重、不支持市场的 ValueError、SELL 单绕过敞口检查。
- **端到端 CLI**:用 `click.testing.CliRunner` 跑 `quant ingest / symbols / backtest`,mock 掉 yfinance。

添加新 adapter 时,参照同目录现有 test 文件的结构即可,contract 基本一致。

## 常用命令速查

```bash
# 开发
uv run pytest                    # 全跑
uv run pytest -k ingest          # 关键字过滤
uv run ruff format . && uv run ruff check . && uv run mypy src

# 业务
uv run quant ingest -s us.stock.AAPL --start 2020-01-01
uv run quant backtest -s us.stock.AAPL --engine vbt --fast 10 --slow 30
uv run streamlit run src/quant/app/dashboard.py
```

## 进一步阅读

- [configuration.md](configuration.md) —— 所有配置点
- [glue_code.md](glue_code.md) —— 胶水代码清单
- [dependencies/](dependencies/) —— 各依赖的作用与选型理由
- 根目录 `README.md` —— 面向用户的英文文档
- 根目录 `CLAUDE.md` —— 给 Claude Code 后续 session 读的,密度更高
