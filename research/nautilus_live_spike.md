# Nautilus TradingNode spike — backtest-live parity (qs-lve.7)

_2026-07-22 · epic `qs-lve` · feeds the engine-route decision `qs-lve.8` · ADR-0008._

## 问题

我们的 `Strategy`(经 `strategy/adapter.py` 契约)能不能跑进 Nautilus 的 live `TradingNode`,
并保住 Nautilus 招牌的 **backtest-live parity**(同一份策略代码回测=实盘)?若能,0.6 的 event-driven
实盘就是「深化已在栈内的 Nautilus」而非引 LEAN(ADR-0008)。

## 结论(verdict)

**可行,机制已在本仓 hermetic 证明。** 推荐引擎路线 **B(采用 Nautilus `TradingNode`)**,待
sandbox socket 实测(需 creds + 网络,见下「剩余」)后由 `qs-lve.8` 定案。

## 做了什么(本 PR)

给 `NautilusEngine` 加了一条 **incremental(live-shaped)signal source**(`signal_source=`,默认
`precompute` 不变):

- `precompute`(旧,回测):`strategy.signals(bars)` 一次算完整段,回放。**要求预知未来 bar** → 回测专用。
- `incremental`(新,qs-lve.7):在第 k 根 bar 上,策略**只看 `bars[:k+1]`**——正是 live `TradingNode`
  的截断语义(`on_bar` 逐根、按序触发,永不见未来)。

两条源的**下单逻辑(`on_bar`)完全相同**;只有「entry/exit 决策从哪来」不同。这正是 live 策略与回测
策略的唯一差异点。

## 证明了什么(hermetic,`tests/backtest/test_nautilus_engine.py`)

- `test_incremental_matches_precompute_for_causal_strategy`:对一个**因果**策略(仅用 `close` +
  `shift(1)`,无前视),incremental 源与 precompute 源产出**逐笔相同的成交**(`assert_frame_equal`
  on `trades`)与**逐点相同的净值曲线**(`assert_series_equal` on `equity`)。→ **parity 成立**。
- `test_incremental_source_produces_the_trade`:incremental 源真的会下单成交(非空跑)。
- 关键洞察:`signals(bars[:k+1]).iloc[-1] == signals(full_bars)[k]` 对**因果**策略恒成立——这**正是**
  `run_experiment` 的 `truncation_invariance` 闸已强制的性质。**过研究闸的策略天然拿到 parity;
  前视策略会 diverge,而它们本就被闸门拒掉。** 两套纪律在这里对齐,不是巧合。

即:**同一个 Strategy 已经能在 Nautilus 里 event-driven 地跑,且与回测逐笔一致。** 从这里延伸到
`TradingNode`(live 节点)= 复用同一策略类 + 换一个 live 数据 feed + 一个 live ExecutionClient。

## 剩余(本 spike 未覆盖,需后续票 / creds)

hermetic 环境无券商 creds、无网络,故**真实 sandbox socket 闭环**(TradingNode → OKX testnet /
Alpaca paper 的 data→signal→order→fill)未在此跑通——这是 AC① 的剩余手动步骤,依赖:

- **`qs-lve.10`** live 行情 feed(TradingNode 的 `DataClient`);
- **`qs-lve.3`** 开机对账(Nautilus 自带 `generate_*_reports`,接线即可);
- **`qs-lve.4`** 实时 RiskEngine(Nautilus 自带 `TradingState` HALTED/REDUCING + `OrderDenied`);
- **`qs-lve.2`** 券商工厂(已落地)提供的 venue 选择 + arming。

## 坑 / 待验证缺口(Nautilus 文档核实,写进计划防漂移)

- **`TradingNode` 单进程单例**:一进程只能一个 node,并行 = 多进程(多策略挂同一 node 内)。
- **期权/期货保证金**:仅 per-instrument `margin_init/maint`,**无 SPAN/组合保证金**证据——重衍生品
  场景需另评(这正是 LEAN 唯一真优势,ADR-0008)。
- **期权撮合 quote-driven,无 L2 队列**;每 venue adapter 的订单类型覆盖需逐页核。
- incremental 源在**回测**里每根重算 `signals(bars[:k+1])` 是 O(n²)(可接受,回测规模小);live 里
  每根只算一次当前窗口,无此问题。真要在回测大规模用 incremental,可加增量缓存(非本票)。

## 给 qs-lve.8 的输入(引擎路线 A vs B)

| | A:自扩 `LiveHeartbeat` 为 feed 事件驱动 | B:采用 Nautilus `TradingNode` |
|---|---|---|
| 事件环/OMS | 自建(重造 Nautilus 已有的) | 复用(经生产验证) |
| 与本 spike | 不复用本证明 | **直接复用**:同一 Strategy 已 event-driven 且 parity |
| parity | 需自证 | Nautilus 一等特性 + 本 PR 已证机制 |
| 成本 | 高(自建事件总线/exec/对账) | 中(接 DataClient/ExecClient + 复用策略类) |
| 资产/adapter | 自接每个 venue | IB/Binance/Bybit/OKX/… 现成 |

**倾向 B**,理由是本 spike 已证「同一 Strategy 在 Nautilus 里 event-driven 跑且与回测逐笔一致」——延伸到
`TradingNode` 是最短路径;A 等于重造 Nautilus 已有的东西。**最终由 `qs-lve.8` 在 sandbox socket 实测后
拍板并回写 ADR-0008 addendum。**
