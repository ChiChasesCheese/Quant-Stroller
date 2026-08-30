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

## Addendum(2026-07-22,qs-lve.8):event-driven 引擎路线定案 = B(采用 Nautilus TradingNode)

`qs-lve.7` spike(`research/nautilus_live_spike.md`)在本仓 hermetic 证明:给 `NautilusEngine` 加
`signal_source="incremental"`(第 k 根 bar 策略只看 `bars[:k+1]`,即 live `TradingNode` 的截断语义)后,
**因果策略的 incremental 源与 precompute 源产出逐笔相同成交 + 逐点相同净值**——即同一个 `Strategy`
已经能在 Nautilus 里 event-driven 地跑且与回测一致。基于此证据,定案:

- **路线 B(采用 `TradingNode`)**,不走路线 A(把 `LiveHeartbeat` 自扩成完整 feed 事件环)。理由:
  A 等于重造 Nautilus 已有且经生产验证的 OMS 事件总线 / ExecEngine / RiskEngine / 对账;B 直接复用
  spike 已证的策略类,并白拿 backtest-live parity、多 venue adapter、`TradingState` 风控、四报告对账。
- **parity 判据**:只对**过 `truncation_invariance` 闸的因果策略**保证 live==backtest;前视策略 diverge
  且本就被研究闸拒——两套纪律对齐,不额外造判据。
- **日频不动**:横截面日频保持 `LiveEngine` reconcile-tick;`TradingNode` 只承载分钟/秒/tick 的
  event-driven 路径(频率阶梯 `qs-lve.12`)。**不双开两套 live 引擎**——按 cadence 分流。

**定案的前置门(gating checklist,未过则回退重议,不默认推进)**:

1. **sandbox socket 实测**(需 creds + 网络,非 hermetic):`TradingNode` → OKX testnet / Alpaca paper
   跑通一条 `data→signal→order→fill` 闭环(`qs-lve.7` AC①的剩余手动步骤)。
2. 依赖件到位:`qs-lve.10`(live feed `DataClient`)、`qs-lve.3`(开机对账,复用 Nautilus
   `generate_*_reports`)、`qs-lve.4`(实时 RiskEngine 闸)。
3. **重衍生品缺口复核**:若 0.6 后续重心转向上市期权/期货组合保证金,Nautilus 仅 per-instrument
   `margin_init/maint`(无 SPAN)——那一刻须重开 LEAN 对比(ADR 正文「唯一 LEAN 真赢」条)。

在 1–2 未实测通过前,B 是**证据支持的方向**而非**已验收的实现**;`qs-lve.9`(Strategy 事件回调)
按 B 推进,但 `TradingNode` 生产接线的验收系于上述 checklist。

### 0.6 engine-route 定案(qs-lve.8,2026-07-23)——决策闸正式收口

上面的 addendum 由 `qs-lve.7` 的 PR(#469)在提交 spike 时预写,内容已成立;本节是决策闸票
`qs-lve.8` 对它的**正式确认 + 收口**(AC①②③④),把「证据支持的方向」钉成「团队定案」,并把
spike 未覆盖的坑显式转成待验票据,不留隐含假设。

**定案:路线 B(采用 Nautilus `TradingNode`)。** 不追加评估路线 A。理由不变:`qs-lve.7` 已
hermetic 证明——对**过 `truncation_invariance` 闸的因果策略**,`bars[:k+1]` 截断语义(live 的
逐 bar 触发)与 `precompute` 全量回放产出逐笔相同成交、逐点相同净值。这不是「大概率一致」而是
**同一份代码路径的数学恒等**(`signals(bars[:k+1]).iloc[-1] == signals(full_bars)[k]` 对因果策略
恒成立,正是研究闸已强制的性质)。从「同一 `Strategy` 已经在 Nautilus 里 event-driven 跑且与回测
逐笔一致」延伸到 `TradingNode`,只是换一个 live `DataClient` + live `ExecutionClient`,不是重新
证明 parity。路线 A(把 `LiveHeartbeat` 从 cron 升级成完整 feed 事件环)意味着**手搓一遍 Nautilus
已经生产验证过的 OMS 事件总线 / ExecEngine / RiskEngine / 四类对账报告**——重造轮子且拿不到
parity 的免费证明,ROI 为负。

**诚实的权衡与已知未证项(不美化)**:

- **`TradingNode` 单进程单例**:一个进程只能挂一个 node;要并行多策略/多账户 = 多进程各起一个
  node,不是 node 内部原生多路复用。这是运维成本,不是 blocker,但部署形态(systemd/容器数量)
  要按这个假设设计,不能默认「一个 node 打天下」。
  <br>比路线 A 更公平地说:路线 A 若自建事件环,同样要解决多策略并行,只是把这个问题从「起几个
  进程」换成「自己的事件环怎么调度」——并不天然更省,只是把成本转移到了我们自己头上而已。
- **sandbox socket 真实闭环还没跑通**。`qs-lve.7` 证明的是 hermetic 环境下 `NautilusEngine`
  内部两条 signal source(`precompute` vs `incremental`)在 `BacktestEngine` 上的逐笔一致
  ——**不是** `TradingNode` 连真实 OKX testnet / Alpaca paper 的 socket 往返。后者需要 creds +
  网络,spike 明确留白(见上方「剩余」)。在这条被实测跑通前,B 是**证据支持的方向**,不是
  **已验收的实现**——决策本身不因此改变(证据的方向性已经很强),但生产上线门槛没有降低。
  新开 `qs-lve.17` 补this 缺口(见下)。
- **重衍生品**(上市期权/期货组合保证金 SPAN)仍是路线 B 唯一的真实短板,ADR 正文已记录;0.6
  当前重心不在这里,先不因此改判。

**不双开两套 event-driven 引擎(边界明确)**:

- **`LiveHeartbeat` / `LiveEngine` reconcile-tick** 作为**日频**路径——横截面日频调仓的
  reconcile-tick 形状本就正确(拉一次目标持仓、diff、发单、收工),没有理由为它套一层事件循环。
  这不是「路线 A 的残留」。
- **`TradingNode` 承载全部 intraday/event-driven 路径**(分钟/秒/tick,频率阶梯 `qs-lve.12`)。
  同时只有一个事件驱动引擎(TradingNode),不会有第二套自建的事件循环与它并行竞争同一职责。
  任何新 issue 若提议给 `LiveHeartbeat` 加 feed 订阅/事件回调,视为违反本决策,先回来改这份 ADR。

### Addendum(2026-07-24)·日频 tick 非永久:冻新功能 → parity → deprecate

架构复审修正上文「永久性的按 cadence 分流」的**终点语义**(能力分工仍对;寿命不是永远两套):

1. **v0.6 期间**:`LiveEngine.tick` **冻新功能**(只修 correctness / 接线 bug);日频 papertrack /
   Prefect book 仍走它。`TradingNode` 是关键路径(`.9→.10→.11→.17→.13`)。
2. **验收后**:日频 XS book 也须能经 Node(或薄封装)跑通 paper;保留 tick↔Node **parity 金样**。
3. **终态**:`LiveEngine.tick` **deprecate 删除**;执行底座统一到 Nautilus `TradingNode`。
   研究闸仍是便宜的 `VectorEngine`(本 ADR 决策 2 不变)。
4. **删除前置**(缺一不可):① `.17`+`.13` 绿;② 日频 book 经 Node paper;③ papertrack/scheduler
   迁走;④ parity 金样入库。未满足前禁止删 tick。

配套总览页:[14 · vectorbt / Nautilus 与本仓引擎搭配](../architecture/vectorbt-nautilus-and-our-engines.md)。
计划票占位(phase 后再开 bd):`plan-deprecate-liveengine` 等,见该页 §6.2。

**v0.6 完成定义(2026-07-24 复审,硬关闸)**:

| 关闸 | 票 | 备注 |
|---|---|---|
| TradingNode 链 + 首个日内 paper | `qs-lve.9`…`.17`→`.13` | 验收猪方向:隔夜动量的**日内执行腿**(`qs-1yp.10`) |
| overnight 真成本重裁 | `qs-z2m8` | **已结:REJECT** — research DSR fail @aggressive/central; live Sharpe 0.40; 撤销 confirmed |
| Clarabel 误诊洗净 | `qs-6d25` | 撤回叙事 + 正确 γ 重跑 |
| 非硬关闸 | `qs-kuuy` 批量 / `qs-y1na` 期权 | 并行或 post-v0.6 |

**下游子票地图**(`qs-lve` epic 下,均已存在或本票新开,均标注依赖路线 B):

| 票 | 内容 | 状态 |
|---|---|---|
| `qs-lve.9` | Strategy ABC 事件回调 `on_bar`/`on_tick`/`on_quote`,批路径不动 | 已存在,依赖本票 |
| `qs-lve.10` | live L1 feed handler(`TradingNode` 的 `DataClient` 数据源) | 已存在;自建 quant.data.feed 包已退役(qs-6yyk.2)—— 零 vendor transport、零消费者,`.17` 改接 Nautilus `DataClient` 原生 |
| `qs-lve.11` | tick→bar 聚合,评估直接用 Nautilus `BarAggregator` | 已存在 |
| `qs-lve.13` | 首个日内策略双闸后跑到 paper(event-driven 落地证据件) | 已存在,依赖 `.9/.11`,新增依赖 `.17` |
| `qs-lve.14` | 实时持仓/PnL + reconcile → ledger | 已存在 |
| **`qs-lve.17`** | **新开**:把 Strategy 组装进真正的 `TradingNode`(接 `.10` 的 `DataClient` + 一个包 `broker_factory`/`qs-lve.2` 的 live `ExecutionClient`),补上 gating checklist 第①条的 sandbox socket 实测 | 新增,parent `qs-lve`,依赖 `.4/.9/.10`,阻塞 `.13` |

`qs-lve.9`/`.10`/`.11`/`.13`/`.14` 逐一核对过 `bd show`,范围与本决策不重叠、无需拆分或合并。
唯一缺口是「把三件(Strategy 事件回调 + live feed + live exec)真正接成一个可跑的 `TradingNode`
并过 sandbox 实测」——这段此前没有专属票据(`qs-lve.7` 的 spike 只在 `BacktestEngine` 内部验证
了 signal source 的因果 parity,从未实例化 `TradingNode`),故新开 `qs-lve.17`。
