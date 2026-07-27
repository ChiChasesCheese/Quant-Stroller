# 13 · 实盘 & event-driven 引擎(0.6)

> 0.6 版本重点。把 [8b · HF×AI 差距计划](hf-ai-gap-plan.md) 里一直被 defer 的「执行」线做深:
> **dry-run→live 接通** + **频率从日频拉到分钟/秒/tick** + **event-driven**。方向决策见
> [ADR-0008](../adr/0008-live-event-driven-nautilus-not-lean.md)。本页是「先钉死再开票」的全量
> 对比:现状 vs Nautilus vs LEAN 三方对照、机构级交易引擎需求逐项打分、频率阶梯、event-driven
> 架构、测试计划、rollout 相位与票图(epic `qs-lve`)。

## 0. 一句话

要「全资产 + event-driven 实盘 + 套我们的反自欺闸」,最省的载体是**深化已在栈内的 Nautilus
`TradingNode`**(backtest-live parity、event-driven、多 venue),**不是**引一个 C# 单体 LEAN。
闸门层留在便宜的 `VectorEngine` 不动;Nautilus 当确认层 + 实盘层。LEAN 唯一真赢的是上市期权/
期货 + 组合保证金成熟度——若 0.6 重心不在重衍生品,引入它是负 ROI。

## 1. 现状(核实,勿当叙事)

- `LiveEngine`(`execution/engine.py`)= **一次 reconcile tick**:拿 marks + 目标权重,对账
  broker 持仓,按实时 equity 定量,过 `RiskManager`,经 `BrokerRouter` 下单。
- **dry-run vs live = router 后面挂哪个 broker**(`venue_mode` → `broker_factory`;P0
  `qs-lve.2`/`.6` 已关)。外环 while/cron + 成交幂等落 `TradeDB`;开机对账 /
  单调订单状态机 / RiskEngine 已硬化(`qs-lve.3`/`.5`/`.4`),hermetic 组合于 `.16`。
- **`LiveEngine.dry_run` 字段**仍 vestigial(`qs-v7m0`);真开关是 broker 身份。
- **频率**:横截面日频再平衡仍走 tick;**无**生产 TradingNode、无 Strategy 事件回调
  (欠 `.9`/`.11`/`.17`)。实时 feed 的**纪律层**已落地(`qs-lve.10` → `quant.data.feed`,§5.1),
  但仓内仍**无** vendor transport,marks 仍由调用方注入。
- Nautilus 在本仓已用 `BacktestEngine` 路径(`NautilusEngine` / book e2e)做确认闸;
  **`TradingNode`(实盘节点)仍为零**——定案见 ADR-0008;`tick` 终态 deprecate 见
  ADR 2026-07-24 addendum 与 [14 · 引擎搭配](vectorbt-nautilus-and-our-engines.md)。

## 2. 机构级交易引擎需求 · 逐项打分

分级:**[NN]** 非可协商(错=亏钱/坏状态,与速度无关)· **[SCALE]** 生产成熟度(多策略/多账户需要)
· **[LAT]** 延迟奢侈(仅逼近 HFT 才重要,propshop 可 defer)。打分:✅有 · 🟡部分/需接线 · ❌缺 · ⛔不适用。
Nautilus 列据其官方文档(`nautilustrader.io/docs`);LEAN 列为定性参照。

### 2.1 市场数据面

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| feed handler:venue 原生→归一 schema | [NN] | 🟡 `data.feed` 纪律层已落地(`qs-lve.10`,§5.1);**仓内无 vendor transport**(`.17`) | ✅ DataEngine + venue adapter | ✅ |
| tick/quote/trade 归一 | [NN] | ✅ `TradeTick`/`QuoteTick` ≡ `TICK_COLS`/`LOB_COLS`(`qs-lve.10`) | ✅ QuoteTick/TradeTick/OrderBookDelta | ✅ |
| 序列 gap 检测 + 重连恢复 | [NN] | 🟡 `FeedGap` + 有界退避重订阅,hermetic 已验;**真 socket 未验**(`.17`) | ✅ | ✅ |
| L1/L2/L3 订单簿 | L1[NN] | ❌ | ✅ L1/L2/L3 + OrderBookDepth10 | ✅ L1/L2 |
| 历史+实时统一(同一代码路径) | [NN] | 🟡 回测统一,实盘缺 | ✅ 三环共架构 | ✅ |
| 纳秒时间戳 / PTP 时钟同步 | [LAT] | ⛔ defer | 🟡 纳秒分辨率 | 🟡 |

### 2.2 订单管理(OMS)

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| 显式订单状态机(含 in-flight 态) | [NN] | 🟡 PaperBroker 有基本态;live 未验 | ✅ INITIALIZED→…→FILLED + PENDING_UPDATE/CANCEL | ✅ |
| client_order_id ≠ venue id(对账 join 键) | [NN] | ❌ | ✅ | ✅ |
| 幂等:每个 fill/trade_id 恰一次(重连去重) | [NN] | 🟡 TradeDB 幂等 submit;fill 去重未验 | ✅ LiveExecEngine 预过滤 | ✅ |
| 部分成交 + overfill 处理 | [NN] | 🟡 | ✅ | ✅ |
| amend/cancel + in-flight 守护 | [NN] | ❌ | ✅ | ✅ |
| 父子/OCO/OTO/bracket | [SCALE] | ❌ | ✅ order list + contingency | ✅ |
| 全订单类型(9 种)+ TIF + post/reduce-only | [SCALE] | 🟡 market/limit | ✅ 9 型 + 仿真缺失型 | ✅ |

### 2.3 执行(EMS)

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| TWAP/VWAP 调度算法 | [SCALE] | 🟡 AC 轨迹(`optimal_execution`) | ✅ TWAP 内置 + ExecAlgorithm 扩展 | ✅ |
| POV / IS | [SCALE] | ❌ | 🟡 可扩展 | ✅ |
| 智能路由 SOR(多 venue) | [SCALE]/[LAT] | ❌ | 🟡 多 venue 但非竞速 SOR | ✅ |
| TCA(实测成本 vs 到达价) | [NN]-诚实 | 🟡 FillTCA 三价缝(`qs-lop`) | 🟡 事件可算 | ✅ |

### 2.4 盘前 & 实时风险(SEC 15c3-5 市场准入)

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| 盘前校验闸:不过则不达 venue | [NN] | 🟡 RiskManager 仅 BUY 前单检 | ✅ RiskEngine → OrderDenied | ✅ |
| 仓位/gross-net/名义上限 | [NN] | 🟡 部分 | ✅ max_notional_per_order + instrument max | ✅ |
| fat-finger(价格 collar/最大单量) | [NN] | ❌ | ✅ 精度/量界/价校验 | ✅ |
| 下单限速 | [NN] | ❌ | ✅ submit/modify 限速 | ✅ |
| kill-switch / halt(全局+按策略) | [NN] | ❌ | ✅ TradingState ACTIVE/REDUCING/HALTED + ShutdownSystem | ✅ |
| 保证金/购买力检查 | [NN] | ❌ | ✅ 非保证金账户余额影响检查 | ✅ |
| 回撤熔断 / 按 pod 风险预算 | [SCALE] | 🟡 book gate 离线 | 🟡 TradingState 可编排 | 🟡 |

### 2.5 持仓 & PnL

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| 实时持仓 + NETTING/HEDGING 语义 | [NN] | 🟡 `PositionKeeper` 自持净额账(qs-lve.14);hedging 未做 | ✅ 显式 netting/hedging + 虚拟持仓转换 | ✅ |
| 每 tick mark-to-market + 已/未实现拆分 | [NN] | ✅ `positions.mark_to_market`(缺/陈旧 mark 报 unmarkable,不按成本充数) | ✅ | ✅ |
| 费用/资金费折进 realized | [NN] | 🟡 手续费经 `resolve_fee_bps` 折进 realized(qs-lve.14);资金费未做 | ✅ | ✅ |
| 多币种记账 | [SCALE] | 🟡 按 quote 币种分账 + 注入 FX 才聚合,缺汇率拒给总额;历史汇率未做 | 🟡 | ✅ |
| 公司行动(拆股/分红)调整 | [SCALE]/股[NN] | 🟡 PIT 复权在数据面 | 🟡 | ✅ |

### 2.6 对账 & 状态恢复(小系统最爱跳过、最常被坑)

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| 开机对账 vs venue(拉单/仓/成交合并) | [NN] | ❌ | ✅ OrderStatus/Fill/PositionStatusReport + 合成缺失事件 | ✅ |
| 孤儿单处理(成交了但会话掉线没收到) | [NN] | ❌ | ✅ 重连检出 + external_order_claims | ✅ |
| 事件溯源(durable 事件存储=真相,cache 是投影) | [NN] | 🟡 TradeDB 落盘;非事件溯源真相 | ✅ event store 为权威 | 🟡 |
| crash-only:启动=崩溃恢复同一路径 | [NN] | ❌ | ✅ | 🟡 |
| 幂等重放(每逻辑消息恰一条) | [NN] | 🟡 订单 `client_id` + 成交 `fill_id` 双层去重(qs-lve.5/.14);feed 序列去重欠 `.10` | ✅ 序列去重 | 🟡 |
| 坏数据 fail-fast(NaN/溢出→崩非静默) | [NN] | 🟡 audit 闸在数据面 | ✅ 数据完整性优先于可用性 | 🟡 |

### 2.7 运维 / SRE

| 能力 | 级 | 现状 | Nautilus | LEAN |
|---|---|---|---|---|
| 每模块心跳 + 无响应重启 | [NN] | 🟡 LiveHeartbeat 有环无监控 | ✅ 组件 FSM + 心跳 | ✅ |
| 监控/告警(对齐交易时段) | [SCALE] | 🟡 DecayMonitor/notify | 🟡 | 🟡 |
| 延迟预算测量归因 | [LAT] | ⛔ defer | 🟡 | 🟡 |
| HA/failover / 灾备 | [SCALE] | ❌(可接受手动重启) | 🟡 | ✅ |
| 密钥管理(key 不进码) | [NN] | ✅ Settings/.env | ✅ | ✅ |
| 状态外置(Redis/PG 后备) | [SCALE] | ❌ | ✅ MessageBus→Redis;Cache→Redis/PostgreSQL | 🟡 |

### 2.7b 常驻持仓/PnL 对账(qs-lve.14)

`quant.execution.positions` 是 §2.5 + §2.6 落地的那一块,刻意长成**观察者**而非第二套 OMS:

- **持仓**:`PositionKeeper.observe(tick_result)` / `.sync_from_trade_db(db)` 把已发生的成交按
  平均成本折进本地账。下单路径仍只有 `LiveEngine.tick → BrokerRouter → BaseBroker`。
  幂等键 = `fill_id`(venue id,退化到 qs-lve.5 的 `client_id`),所以崩溃重启重放整本
  `TradeDB` 是零成本操作。
- **marks 靠注入**:`marks_source: Callable[[], Mapping[Symbol, float | Mark]]`。生产供给方是
  `qs-lve.10` 的 live feed;本模块**不 import** feed 包,paper/回测直接喂 tick 的 dict。
  配了 `max_staleness_sec` 后,**无时间戳的 mark 也算不可验证**(`undated_mark`)——
  证不了新鲜就不当新鲜。
- **对账**:`LivePositionMonitor.reconcile()` 与开机闸(`boot_reconcile`,qs-lve.3)分工明确
  ——开机闸 fail-closed 拦第一单,常驻对账**报告**而不 halt,两者共用同一个 `qty` 容差
  (`ReconcileTolerance.qty_abs is boot_reconcile._QTY_TOL`),不会各自有一套「相等」。
  破口分类:`quantity` / `price` / `unknown_position`(孤儿或只在我们这边) / `pnl`(venue
  equity vs 现金+我们的市值) / `unmarkable` / `missing_fx`。
- **落账**:每次对账(**含 clean**)写 `research/ops/reconcile_ledger`,复用
  `experiment.ledger.record`(一次一 parquet,按 `run_id` 幂等);超阈值才经
  `NotificationManager` 发 `live_reconcile` 告警。这条线是 `qs-av1` 一直缺的 live/paper
  reconcile→ledger 闭环。

未在 hermetic 测试内验证的部分(需真 broker/feed):真实 venue 的 `positions()` 字段语义
(均价是否含费、是否已按公司行动调整)、跨会话陈旧 mark 的真实时间戳分布、非 1.0 汇率下与
单币种现金账 broker 的 equity 交叉核对。

### 2.8 打分小结

- **现状**:强在数据面 PIT/audit 与研究闸;实盘侧**几乎所有 [NN] correctness 件缺失或未接线**
  ——这正是 0.6 P0 要补的(§7 的 `qs-lve.2–.6`、`.14`、`.16`)。
- **Nautilus**:恰好在 propshop 的 [NN] 非可协商件上全绿(确定性单线程核 + parity、显式订单
  状态机、RiskEngine deny 闸、netting/hedging、四报告对账 + trade_id 去重、crash-only 事件溯源、
  fail-fast)。缺口都在 **[SCALE]** 档:VWAP/POV/IS、SOR、TCA、多币种/公司行动、HA/监控——是成熟度工作,
  **不是延迟奢侈**。
- **LEAN**:全绿但在 C# 单体,和 Nautilus 能力高度重叠;**唯一独占优势 = 上市期权/期货 + 组合
  保证金(SPAN)成熟度**。
- **关键结论**:propshop 的非可协商件全是 **correctness,不是速度**([LAT] 列可整列 defer)。

## 3. 三方对比(现状 LiveEngine · Nautilus TradingNode · LEAN)

| 维度 | 现状 reconcile-tick | Nautilus TradingNode | LEAN |
|---|---|---|---|
| 语言/进程 | Python in-process | **Rust 核 + Python,已在栈内** | C# runtime,进程外 |
| 与我们 ABC | `BaseBroker`/`BrokerRouter` 原生 | `adapter.py` 桥已接回测,延伸到 live | 缝外异构 |
| backtest-live parity | 🟡 同 tick 逻辑但非同引擎 | ✅ **一等特性**,同 Strategy 零改 | 🟡 |
| event-driven | ❌ cron 轮询 | ✅ MessageBus 单线程确定性事件核 | ✅ |
| 资产覆盖 | 股/币现货/永续/FX/CN/预测市场 | + 上市期货/期权(dated,BS greeks,≤4 腿) | + 期权/期货最成熟 |
| venue adapter | CCXT/Alpaca(未接线) | IB(股/期/期权/FX)、Binance/Bybit/OKX/Deribit/dYdX/Hyperliquid/Polymarket/Databento… | 券商广 |
| 反自欺闸 | 上游 VectorEngine | 上游 VectorEngine(不变) | 需自接,且重到扫不动 |
| 接线成本 | — | 中(复用桥 + 补 correctness) | 高(引 C# runtime + IPC) |
| 独占优势 | — | 已在栈内 + parity | 期权/期货 + SPAN 保证金 |

**待验证缺口(`qs-lve.7` spike 证伪/证实)**:Nautilus 期权/期货仅 per-instrument
`margin_init/maint`,无 SPAN/组合保证金证据;期权撮合 quote-driven 无 L2 队列;每 venue adapter
订单类型需逐页核;`TradingNode` **单进程单例**(并行=多进程,一 node 内挂多策略)。

## 4. 频率阶梯(日 → 分 → 秒 → tick)

把「再平衡频率」做成一等 **cadence 轴**(`qs-lve.12`),不是一刀切:

| 档 | 触发 | 引擎路径 | 数据 | 典型 |
|---|---|---|---|---|
| **日频** | EOD cron | reconcile-tick(**保持**,那形状本就对) | 日 bar/panel | 横截面 L/S、慢因子 |
| **分钟** | 分钟 bar 事件 | event-driven | tick→time bar 聚合 | 日内 session_aware |
| **秒** | 秒 bar / quote 事件 | event-driven | tick→秒 bar / quote | 快日内 overlay |
| **tick** | trade/quote 事件 | event-driven | raw tick / L1-L2 | 微结构(data-gated) |

- 日频**不动**:横截面权重天然「EOD 算权重→对账下单」,cron reconcile-tick 是对的,不强上事件环。
- 分钟/秒/tick 走 event-driven:Nautilus `BarAggregation`(time/tick/volume/value + imbalance/runs
  + Renko;INTERNAL 自建或 EXTERNAL venue 提供;纳秒分辨率)聚合,喂事件回调。
- cadence 进 `market_config`/`BookSpec`,同时驱动**年化因子**与 **session 边界**。
- related:`qs-1yp.11`(Tick/LOB 缝已落地录制侧)、`qs-2f6`(日内 R2 持久化)、`qs-w3l`(慢+快
  overlay)、`qs-3dx`(盘前盘后 session)、`qs-1yp.10`(首个日内 alpha)。

## 5. Event-driven 架构(目标形态)

Nautilus 事件流(据官方文档),映射我们的 Strategy:

```
数据: venue adapter → QuoteTick/TradeTick/Bar → DataEngine(cache-then-publish)
      → MessageBus topic(data.quotes.<venue>.<sym>)→ Strategy 事件回调
下单: Strategy.submit_order() → RiskEngine 盘前闸(deny 则不达 venue)
      → ExecutionEngine → ExecutionClient/adapter → venue
      → venue 事件(Accepted/Filled/Canceled/Rejected)→ ExecutionEngine
      → 更新 Cache + Portfolio(持仓/PnL)+ 回传 Strategy
```

对我们意味着:
- **Strategy ABC 增事件回调**(`qs-lve.9`)`on_bar`/`on_tick`/`on_quote`,**保留** `signals(bars)
  →Signal` 批路径——truncation-invariance 闸依赖它,研究/回测语义不变。
- **RiskEngine deny 闸**替我们把 §2.4 的 [NN] 件落到「不达 venue」的强位置。
- **确定性单线程核**给回测-实盘 parity;网络 I/O/持久化在别的线程经 MessageBus 回灌。
- 引擎路线(A 自扩 `LiveHeartbeat` 为 feed 事件驱动 / B 采用 `TradingNode`)由 `qs-lve.8` 在
  `qs-lve.7` spike 证据上定夺,回写 ADR-0008 addendum——**不预设**、**不双开两套 live 引擎**。

### 5.1 实时行情 feed handler(`qs-lve.10`,已落地)

`src/quant/data/feed/` —— §2.1 打分表里 `feed handler / tick-quote 归一 / 序列 gap + 重连`
三行的**我方实现**(此前全 ❌)。它是 `.17` 那个 Nautilus live `DataClient` 的数据源,
也是 `.11` bar 聚合的输入;`.14`/`.15` 消费它的 gap 记录。

```
FeedTransport(一次 venue 会话,唯一 vendor-specific 的部分)
  → ReconnectingFeed(时间戳纪律 + staleness + 有界退避/重订阅)
  → LiveFeed 消费者(FeedMarks → LiveHeartbeat.run(marks_fn=…);qs-lve.17 的 DataClient)
```

| 件 | 落法 |
|---|---|
| 归一事件族 | `TradeTick` / `QuoteTick`,字段与 `quant.data.tick.base` 的 `TICK_COLS`/`LOB_COLS` **1:1**;`trades_to_frame`/`quotes_to_frame` 直出规范帧。**不另起第二套 schema** |
| 双时钟 | `ts`=venue 事件时间、`recv_ts`=本地接收时间(录制回放**无**本地时钟 → `None`,不伪造);`skew_sec` 可观测 |
| 顺序纪律 | 每 symbol **单调非降**(等时间戳合法);乱序 → **丢弃,绝不重排**,并发 `DroppedEvent` 记录 |
| 去重 | 有 `seq` 时精确(`seq == last_seq`);无 `seq` 时「同时间戳 + 同 payload」判重——**已知假阳性风险,写在 docstring 里**,能区分的 venue 必须给 `seq` |
| gap | `FeedGap(reason=sequence\|stale\|disconnect\|reconnect)` 是**流里的一等记录**,不是 log 行;**绝不跨 gap 插值** |
| 重连 | 有界指数退避 + jitter(`BackoffPolicy`,可注入 `rand`/`sleep`),重订阅,并发**显式 reconnect gap marker**——断线期间 venue 发过什么就是丢了,**不声称连续性**;退避预算耗尽 → `FeedUnrecoverableError`(大声死,不假装活着) |
| `ReplayFeed` | 确定性 `LiveFeed`,吃事件带或录制的 `TICK_COLS`/`LOB_COLS` 帧,可脚本化断线。**一等交付物**——`.13`/`.17` 无 creds 的 hermetic driver |
| marks | `FeedMarks` 出 `dict[Symbol, float]`,直接塞 `LiveHeartbeat.run(marks_fn=…)`。**stale/gapped/skewed 一律拒服务**:`marks()` 省略(`LiveEngine` 记 `skipped` → 不动作,正确的失败模式),`marks_strict()` 抛 `StaleMarkError` 点名 |

**边界**(勿越):`LiveFeed` 是与 `TickLobSource`(历史/录制)**并列的 typed family**,不往它上面
硬挂 live;永不进 `quant.data.ingest._SOURCE_BUILDERS`,bars SoT 仍是 `raw → bars → panel`。
这里**不**给 `LiveHeartbeat` 加 feed 事件环(那是被 ADR-0008 否掉的路线 A)——feed 只是把
marks 喂进现有 reconcile-tick,event-driven 环归 `TradingNode`。

**未 hermetic 验证**(需 creds + 网络,归 `qs-lve.17`):任何真实 venue 的 wire format /
`seq` 语义 / heartbeat-ping 帧 / 真实网络分区下的重连行为。本仓 0 网络测试只证明**纪律层**
正确,不证明**某家 venue 的适配**正确——仓内没有 vendor transport,`.17` 实现 `FeedTransport` 补上。

## 6. 测试计划(tests-as-spec,`qs-lve.16`)

三层,CI 无网络硬依赖(sandbox e2e 用 `importorskip`/mock 守卫):

1. **零网络单测(correctness 闸,P0)**:订单状态机幂等重放(client_order_id 去重、崩溃重启不重复
   下单)、开机对账漂移分支(孤儿单/持仓不符→halt)、kill-switch/限额/fat-finger/限速熔断、
   netting/hedging 持仓语义、MtM 已/未实现拆分。用录制流,确定性。
2. **backtest-live parity 断言**:同一 `Strategy` 经回测 vs live-node(sandbox)行为一致性容差断言。
3. **sandbox e2e(守卫)**:CCXT testnet / Alpaca paper 跑通至少一条 dry-run 闭环
   (data→signal→order→fill→对账),收据入 PR。

对齐 `tests/README.md` 布局;沿用「改 adapter 先读其测试、加 adapter 镜像 peer」纪律。

## 7. Rollout 相位与票图(epic `qs-lve`)

Epic **`qs-lve`** `[epic] 0.6 实盘 & event-driven 交易引擎`,16 子票,parent-child 挂 epic,
blocks 依赖成图。血脉回指 `qs-1yp`;related `qs-jl1`/`qs-1kr`/`qs-av1`/`qs-1yp.10`/`qs-w3l`/`qs-3dx`。

| ID | P | 组 | 标题 | blocks-on |
|---|---|---|---|---|
| `qs-lve.1` | 0 | docs | ADR-0008 + 本对比 doc + HF scorecard(**本 PR**) | — |
| `qs-lve.2` | 0 | live-enablement | 券商工厂 + paper↔live config 开关注入 BrokerRouter | — |
| `qs-lve.3` | 0 | risk-safety | 开机对账:拉 venue 持仓/挂单,对齐不上 halt | .2 |
| `qs-lve.4` | 0 | risk-safety | 实时 RiskEngine:kill-switch/敞口/fat-finger/限速/回撤熔断 | .2 |
| `qs-lve.5` | 0 | live-enablement | 订单全生命周期持久化 + 幂等崩溃恢复 | .3 |
| `qs-lve.6` | 0 | risk-safety | Live 密钥/配置 + dry-run 护栏(默认 dry-run,显式 arming) | .2 |
| `qs-lve.7` | 1 | event-driven | Nautilus TradingNode spike:一 Strategy 经桥跑通 sandbox | .2 |
| `qs-lve.8` | 1 | event-driven | 决策闸:event-driven 引擎路线 A/B → ADR addendum | .7 |
| `qs-lve.9` | 1 | event-driven | Strategy ABC 事件回调(保留批 signals 路径) | .8 |
| `qs-lve.10` | 1 | market-data | 实时行情 feed handler:L1 订阅 + 归一 + gap 检测 | .2 |
| `qs-lve.11` | 1 | frequency-ladder | Bar 聚合:tick→时间/tick/volume bar(分/秒) | .10 |
| `qs-lve.12` | 2 | frequency-ladder | 频率阶梯 config:cadence 轴驱动再平衡 + 年化 | .9,.11 |
| `qs-lve.13` | 1 | frequency-ladder | 首个日内 event-driven 策略跑到 paper(双闸) | .9,.11 |
| `qs-lve.14` | 1 | live-enablement | 实时持仓/PnL + reconcile→ledger 告警(解阻 qs-av1) | .5,.10 |
| `qs-lve.15` | 2 | ops | Live ops 加固:心跳监控/延迟埋点/重启 runbook/密钥轮换 | .5,.14 |
| `qs-lve.16` | 0 | testing | Live/dry-run 测试计划:sandbox e2e + 幂等/对账/kill 单测 + parity | .3,.4,.5 |

**实施顺序**:

```
.1(docs 本 PR) → .2(券商工厂) → .3/.6(对账+护栏) → .4/.5(风控+订单持久化)
  → .16(correctness 测试绿) → .7(Nautilus spike) → .8(引擎路线定案)
  → .9(事件回调) → .10(feed) → .11(bar 聚合) → .13(首个日内到 paper)
  → .14(实时 PnL 对账) → .12/.15(频率 config + ops 加固)
```

并行域:`.10/.11`(数据面)与 `.7/.8/.9`(引擎路线)文件域基本不相交,可并行。
`.2` 是全局阻塞——所有 live 票等它。

> **ticket 落地**:云端无 beads 库,子票先写文档化回落镜像 `research/backlog/tickets.jsonl`;
> bd 主机上按镜像 `import` 进 beads(SoT)后 `bd dolt push`。

## 相关页面

| 方向 | 页面 |
|---|---|
| 决策 | [ADR-0008](../adr/0008-live-event-driven-nautilus-not-lean.md) |
| 上游 | [9 · 与主流框架差异](vs-mainstream.md) · [8b · HF×AI 差距计划](hf-ai-gap-plan.md) |
| 同域 | [10 · 借鉴 freqtrade](borrowing-from-freqtrade.md) · [3 · 扩展缝](seams.md) · [12 · 高级](advanced.md) · [14 · vectorbt/Nautilus 搭配](vectorbt-nautilus-and-our-engines.md) |

## 外部来源

- NautilusTrader 文档:[architecture](https://nautilustrader.io/docs/latest/concepts/architecture/) ·
  [live](https://nautilustrader.io/docs/latest/concepts/live/) ·
  [execution](https://nautilustrader.io/docs/latest/concepts/execution/) ·
  [orders](https://nautilustrader.io/docs/latest/concepts/orders/) ·
  [data](https://nautilustrader.io/docs/latest/concepts/data/) ·
  [instruments](https://nautilustrader.io/docs/latest/concepts/instruments/) ·
  [integrations](https://nautilustrader.io/docs/latest/integrations/)
- SEC Rule 15c3-5(市场准入,盘前风控底线);OMS/EMS 架构文献;实现细节勿照抄,只借结构与 [NN] 清单。
