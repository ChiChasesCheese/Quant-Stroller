# 架构与数据流

> 这一页讲:数据从哪来、怎么变干净、流到哪去,以及整个系统靠哪几个"插座"拼起来。读完你能看懂任何一个策略文件在整张图里的位置。看不懂的词点[术语表](../reference/glossary.md)。

## 一图看懂数据的旅程

```
 外部数据源                    缓存/清洗                      研究/验证
┌──────────────┐   load_bars   ┌──────────────┐  artifact   ┌─────────────────┐
│ YahooChart   │ ───────────▶  │ CsvBarStore  │ ─────────▶  │ run_experiment   │
│ (美股 v8)     │  只补缺口      │ DuckDBStore  │  清洗+版本化 │  (强制关卡)       │
│ CCXT (crypto)│  缓存优先      │ market_data/ │             │  ├ 防泄漏闸门      │
│ PIT 成分股    │               │ (基线数据)    │             │  ├ 数据质量闸门    │
└──────────────┘               └──────────────┘             │  ├ Deflated Sharpe│
                                                            │  └ 写 ledger      │
                                                            └─────────────────┘
                                                                     │
                                                              verdict: PASS / REJECT
```

**一句话**:数据从源头被拉下来 → 存进本地缓存(下次不重拉)→ 清洗成带版本号的 artifact → 喂给强制关卡 `run_experiment`,关卡自动检验后给出诚实判决并存档。

## 四个"插座"(可扩展点)

整个系统的设计哲学是:**核心逻辑只依赖抽象接口,换实现不影响上层。** 一共四个抽象基类(ABC),想加新东西就实现对应接口:

| 插座 | 文件 | 干什么 | 想加什么就实现它 |
|---|---|---|---|
| `DataSource` | `data/base.py` | 从某个数据源拉 K 线 | 新数据商(Polygon、Tushare) |
| `Factor` | `alpha/base.py` | 从价格算出一列信号 | 新的 alpha 信号 |
| `Strategy` | `strategy/base.py` | 把信号变成买卖决策 | 新交易逻辑 |
| `BaseBroker` | `broker/base.py` | 下单/撤单/查仓位 | 新交易所(IBKR、DEX) |

> 直觉:就像电器都用标准插头。你做一个新数据源,只要符合 `DataSource` 这个"插头形状",上层的策略、回测完全不用改。

## Symbol:贯穿全系统的"身份证"

每个交易标的都用 `Symbol(market, kind, code)` 表示,从字符串 `<market>.<kind>.<code>` 解析:

- `us.stock.AAPL` —— 美股苹果
- `crypto.spot.BTC/USDT` —— 加密货币比特币现货

每一层都靠 `market` 前缀分流:`us.stock` 走美股数据源,`crypto.spot` 走加密数据源。

## 数据层:三件事你必须知道

### 1. 取数永远走 `load_bars` —— 缓存优先,不重复拉

```python
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore

df = load_bars(symbol, start, end, store=CsvBarStore())
```

它**先看本地有没有**,只拉缺的那一段。所以同一份数据重复回测 = 零网络。详见[术语表 · 增量缓存](../reference/glossary.md)。

### 2. 基线数据已经在仓库里(`market_data/`)

仓库里**预置了**一批清洗过的美股/ETF 日线(2004 至今)。你从 main 分支天然继承,直接读、不用重下。

### 3. 横截面股票策略必须用"去偏差"数据

如果你的策略是"给一堆股票排序"(谁强买谁),**绝不能用今天的指数名单套到历史** —— 那就是第 6 课讲的幸存者偏差。要用 point-in-time 成分股:

```python
from quant.data.universe import sp500_close_panel
close, membership, missing = sp500_close_panel(start, end)
# close 已按"每天实际在册的成分股"掩码,跌出指数自动清仓(置 NaN)
```

## 验证层:强制关卡 `run_experiment`

这是整个框架的**心脏**。任何回测都必须穿过它 —— 你只写信号函数,它拥有从数据到判决的整条流水线:

```python
from quant.experiment.harness import run_experiment

result = run_experiment(
    my_signal_fn,          # 输入数据 bundle(dict)→ 输出权重表;函数内 close = bundle["close"]
    {"close": close},      # 键控数据 bundle(至少含 "close" 价格面板)
    family="my_idea",      # 家族标签(用于查重/拥挤检测)
    lookback=126, holding=21,
    n_trials=10,           # 你扫了多少组参数(用于多重检验校正)
    ledger_root=...,
)
print(result.verdict)      # PASS 或 REJECT
```

它自动跑四道闸门(防泄漏 / 数据质量 / Deflated Sharpe / 拥挤),任何一道 blocking 闸门没过就 REJECT,并把这次运行写进 ledger。**为什么需要这些闸门** → [为什么回测会撒谎](why-backtests-lie.md);**怎么动手用** → [跑一个实验](../guides/run-an-experiment.md)。

## 两个回测引擎(双闸:`true AND true`)

- **`VectorEngine`**(向量化研究引擎):purged/embargo OOS + 所有统计闸门的家(防泄漏 / Deflated Sharpe / 拥挤 / DSR·PBO),答"edge 统计上真不真";`session_aware=True` 跑日内。
- **`NautilusEngine`**(基于 NautilusTrader,可选 `[nautilus]` extra):事件驱动、execution-realistic,真实撮合/滑点/佣金,答"扛不扛得住真实成交"。

策略只有**同时**过研究闸门和执行闸门(即 `quant.experiment.promote` 的两闸 funnel)才算 confirmed —— 见 [Citadel 式框架 PRD](../architecture/citadel-framework-prd.md)。两者都返回带 `.equity`(权益曲线)和 `.summary()`(sharpe/回撤等)的 `BacktestResult`。(早期的 `VBTEngine`/`BTEngine` 已在引擎收敛中退役。)

## 配置是文件驱动的

市场规则(交易日历、手续费、最小变动价)不写死在代码里,放在 `config/markets/<market>.yaml`,用 `market_config("us.stock")` 读取。**加一个新市场 = 加一个 yaml + 一个 Symbol 前缀,策略/回测代码一行不用改。**

---

**下一步**:[为什么回测会撒谎](why-backtests-lie.md)(理解闸门存在的理由)或 [跑一个实验](../guides/run-an-experiment.md)(动手)。
