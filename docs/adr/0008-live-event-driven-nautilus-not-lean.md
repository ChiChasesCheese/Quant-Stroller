# 0.6 实盘/dry-run:event-driven 走 Nautilus TradingNode,不采用 LEAN

2026-07-21。0.6 版本重点。承接 [9 · 与主流框架差异](../architecture/vs-mainstream.md) 与
[8b · HF×AI 差距计划](../architecture/hf-ai-gap-plan.md)「执行」行(一直被 defer),
全量对比与需求打分见 [13 · 实盘 & event-driven 引擎](../architecture/live-and-event-driven.md)。

## 背景:一个 scope 转向

`hf-ai-gap-plan.md` 曾把执行厚度列为**刻意不追**(「不追 LEAN/Hummingbot 厚度」)。0.6
明确**改变这个取舍**:我们要把 **dry-run→live 接通**,并把研究/实盘频率从日频拉到
**分钟/秒/tick**,走 **event-driven**。本 ADR 钉死走哪条路——先钉死再开票(epic `qs-lve`)。

现状(核实):`LiveEngine`(`execution/engine.py`)是**一次 reconcile tick**,dry-run 与 live
的唯一区别是 router 后面挂 `PaperBroker` 还是真 `BaseBroker`。但**真 broker 从没在 `src/`
里被构造过**——`CCXTBroker`/`AlpacaBroker` 只在 tests 里实例化,没有 config 开关把它们注入
`BrokerRouter`。而 `LiveEngine.dry_run` 字段声明了却从不被 `tick()` 读(vestigial)。
Nautilus 在本仓也只用了 `BacktestEngine`,其 `TradingNode`(实盘节点)全仓为零。

## 决策

1. **深化已在栈内的 NautilusTrader,而非引入 LEAN。** 实盘/dry-run 的 event-driven 引擎路线
   优先评估 Nautilus **`TradingNode`**(其 `backtest`/`sandbox`/`live` 三环共享同一架构,
   官方一等特性 **backtest-live parity**:同一 `Strategy`/`Actor`/`ExecAlgorithm` 回测与实盘
   零改代码)。复用 `strategy/adapter.py` 的 signal-replay 桥把我们的 `Strategy` 接进去。
2. **反自欺闸门层不动。** `run_experiment` 的 truncation/DSR/purged-CV/ledger 继续活在便宜的
   `VectorEngine` 扫描层——它要跑几百上千次,只有向量层撑得起。LEAN/Nautilus 都是「重的真实
   撮合层」,只能当**确认层 + 实盘层**,替不掉向量层。二闸串联(research AND execution)不变。
3. **correctness 闸先于一切 live 功能。** 按 SEC 15c3-5「市场准入」式底线,先落地五个非可协商
   correctness 件(不因小资金放宽):①paper↔live 券商工厂开关注入 `BrokerRouter`;②开机对账
   (拉 venue 真实持仓/挂单,对齐不上则 halt);③订单全生命周期持久化 + 幂等崩溃恢复;
   ④实时 RiskEngine(kill-switch/halt + 敞口/fat-finger/限速/回撤熔断);⑤实时持仓/PnL 对账
   入 ledger。延迟优化(纳秒时间戳/PTP/L3-MBO/内核旁路)**明确 defer**——propshop 不在 HFT tier。
4. **频率做成一等 cadence 轴。** 日频横截面保持 reconcile-tick(那形状本就对);日内/秒/tick
   切 event-driven 路径,由 Nautilus `BarAggregation`(time/tick/volume/imbalance)聚合。

## 为什么不是……

- **采用 LEAN 全栈**:LEAN 是 C# 内核生产级 OMS,强在上市期权/期货成熟度与开箱券商广度。
  但把它当引擎 = 在我们 Python/ABC 缝之外挂一个 C# runtime + 进程外 IPC,**功能与 Nautilus
  高度重叠**(Nautilus 也覆盖 IB 股/期/期权、多 crypto venue、event-driven live + parity),
  且照样解决不了「便宜扫描层」——LEAN 无 purged-CV/DSR,重到没法为算 DSR 跑上千次。
  唯一 LEAN 真赢的是**上市期权/期货 + 组合保证金(SPAN)成熟度**;若 0.6 重心不在重衍生品,
  引入它是负 ROI。此点对比留在 `live-and-event-driven.md`,并作为 `qs-lve.8` 决策闸的输入。
- **自建第二套实盘事件环**:把 `LiveHeartbeat` 从 cron 改写成完整 feed 事件循环 = 重造一个
  OMS 事件总线/exec engine/reconciliation——正是 Nautilus 已有且经生产验证的东西。是否自建
  留给 `qs-lve.8` 在 spike(`qs-lve.7`)证据上定夺,不预设。
- **只保留 reconcile-tick**:日频够用,但无法承载秒/tick 级 event-driven,与 0.6 目标冲突。
- **把闸门搬上重引擎**:违反二闸设计,毁掉 DSR/PBO 的多重检验前提(需便宜多次采样)。

## Consequences

- 新 epic `qs-lve`(0.6 实盘 & event-driven),16 子票,按 correctness→spike→event-driven→
  频率阶梯→对账→ops 分组,P0/P1/P2 优先级 + blocks/parent-child 依赖成图(见对比 doc §7)。
  血脉回指 `qs-1yp`,复用 `qs-1yp.3`(`LiveHeartbeat`/`TradeDB`)、`qs-1yp.11`(Tick/LOB 缝)、
  `qs-1yp.16`(ProtectionManager)、`qs-1yp.17`(CCXTBroker 精度);related `qs-jl1`/`qs-1kr`/
  `qs-av1`/`qs-1yp.10`/`qs-w3l`/`qs-3dx`。
- 新文档 `docs/architecture/live-and-event-driven.md`(现状/Nautilus/LEAN 三方对比 + HF-engine
  需求打分 + 频率阶梯 + event-driven 架构 + 测试计划),两文件进 mkdocs nav。
- **待验证缺口**(写进计划防漂移):Nautilus 期权/期货只有 per-instrument `margin_init/maint`,
  无 SPAN/组合保证金证据;期权撮合 quote-driven 无 L2 队列;每 venue adapter 具体订单类型需逐页
  核。`TradingNode` 单进程单例(并行=多进程)。这些在 `qs-lve.7` spike 中证伪/证实。
- 云端无 beads 库,子票先写文档化回落镜像 `research/backlog/tickets.jsonl`;bd 主机上按镜像
  `import` 进 beads(SoT)后 `bd dolt push`。
