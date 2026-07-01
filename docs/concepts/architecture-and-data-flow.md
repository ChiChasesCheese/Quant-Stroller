# 架构与数据流(概念版)

数据从哪来、怎么变干净、流到哪去,以及系统靠哪几个"插座"拼起来。工程细节见 [给工程师 · 总览](../engineer/index.md);这里是零基础版。

## 数据的旅程

```
 外部数据源                    缓存/清洗                      研究/验证
┌──────────────┐   load_bars   ┌──────────────┐  artifact   ┌─────────────────┐
│ YahooChart   │ ───────────▶  │ CsvBarStore  │ ─────────▶  │ run_experiment   │
│ CCXT (crypto)│  只补缺口      │ DuckDBStore  │  清洗+版本化 │  ├ 防泄漏闸门      │
│ PIT 成分股    │  缓存优先      │ market_data/ │             │  ├ 数据质量闸门    │
│ cn.stock/npz │               │ (基线数据)    │             │  ├ Deflated Sharpe│
└──────────────┘               └──────────────┘             │  └ 写 ledger      │
                                                            └─────────────────┘
                                                              verdict: PASS / REJECT
```

数据从源头拉下 → 存本地缓存(下次不重拉)→ 清洗成带版本号 artifact → 喂给强制关卡 `run_experiment`,自动检验后给诚实判决并存档。

## 四个"插座"(可扩展点)

核心逻辑只依赖抽象接口,换实现不动上层——就像电器都用标准插头。四个 ABC:

| 插座 | 文件 | 干什么 | 加什么就实现它 |
|---|---|---|---|
| `DataSource` | `data/base.py` | 拉 K 线 | 新数据商(Polygon/Tushare) |
| `Strategy` / `PortfolioStrategy` | `strategy/base.py` | 信号 → 决策 | 新交易逻辑 |
| `BaseBroker` | `broker/base.py` | 下单/查仓 | 新交易所(IBKR/DEX) |
| `BarStore`(Protocol) | `data/storage/base.py` | 存/读 K 线 | 新存储后端 |

逐缝剖析(含契约与如何加):[四大扩展点](../engineer/index.md)。

## Symbol:全系统身份证

`Symbol(market, kind, code)` 从 `<market>.<kind>.<code>` 解析(`us.stock.AAPL` / `crypto.spot.BTC/USDT`),每层靠 `market` 前缀分流。加市场 = 加 `config/markets/<m>.yaml` + 一个前缀,策略/回测零改动。

## 数据层三件事

1. **取数走 `load_bars`**:缓存优先,只拉缺口——同一份数据重复回测零网络。
2. **基线已在仓库**:`market_data/` 预置美股/ETF 日线(2004→今),从 main 继承、直接读。
3. **横截面必须用去偏差数据**:给股票排序的策略绝不能用今天的名单套历史(幸存者偏差)——用 `sp500_close_panel`(PIT 成分掩码,跌出指数自动清仓)。

## 验证层与双引擎

任何回测都穿过 `run_experiment`(研究闸门 + ledger),严谨策略再过 `NautilusEngine`(真实撮合)——两闸都过才算 confirmed(`quant.experiment.promote`)。动手:[跑一个实验](../guides/run-an-experiment.md);为什么:[为什么回测会撒谎](why-backtests-lie.md);引擎细节:[给工程师](../engineer/index.md)。
