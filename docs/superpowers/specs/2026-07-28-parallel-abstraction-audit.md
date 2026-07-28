# 平行抽象审计:Order 状态模型 · LiveEngine(裁决,qs-df69)

**日期** 2026-07-28 · **状态** 已裁决 · **承接** ADR-0010 · **前置** qs-x8s7(替代器)· qs-jao4(硬依赖)

## 0. 范围与不裁决的东西

`BaseBroker` 已在 ADR-0010 的 2026-07-28 补节定论为**留,一等公民**——本票不碰它,不重复论证。

本票收窄到三个裁决:

1. `OrderStatus` 缺 `EXPIRED` —— 现在进行时的信息损失,必须单独裁。
2. `PENDING_CANCEL` / `PENDING_REPLACE` —— 扩态与否,以及与 `InFlightBarrierError` 如何共存。
3. `LiveEngine` —— 与 Nautilus 执行引擎的重叠部分收窄还是保留,以及它与 qs-wnok 的通用
   `BookStrategy` 落地后长期是否并存。

`core.types.Order` 本体 + `to_nautilus_order_status` 映射表的**默认裁决**(保留)在 §4 复核并确认。

判据全程只用一条:「删掉它,Nautilus 能否原生做到,代价是什么」——不是「看起来重复」。

---

## 1. 前置闸门:差异对照表(合并结论之前必须先过)

架构负责人 2026-07-28 追加的闸门要求:任何「合并/退役」结论之前,先列出待合并的 N 套实现在
**语义**上的差异点。判据:差异点为空或都能显式吸收进参数 → 可合并;存在无法吸收的差异 →
保留为显式命名的不同概念。这张表覆盖 §2(状态模型)和 §3(LiveEngine)两处都出现过的
「看起来像同一个东西」候选。

### 1a. `core.types.OrderStatus` + `broker/order_state.py` vs `nautilus_trader.model.enums.OrderStatus`

| 维度 | 我们的 7 态 + 转移机 | Nautilus 14 态(Python)/ 15 态(Rust) | 能否吸收 |
|---|---|---|---|
| 集合关系 | 严格子集(实读确认,A.1) | 超集,多出 `EMULATED`/`RELEASED`(模拟单专用)、`TRIGGERED`(需 stop 单,我们的 `OrderType` 只有 MARKET/LIMIT)、`PENDING_UPDATE`/`PENDING_CANCEL`(见 §2)、`DENIED`(见下) | 多出的三态(`EMULATED`/`RELEASED`/`TRIGGERED`)**不可吸收**——我们没有对应机制,硬搬会引入死代码分支 |
| 语义层 | **域内规则闸**:只在我们 7 态内判「这个转移合法吗」,消费者是 `broker/paper.py` 与 `broker/paper_options.py` 两个 `BaseBroker` 实现自己的撮合循环 | **跨系统聚合状态机**:融合 emulation/GTD 触发/pending-amend 等 FIX 完全不管的概念,消费者是 Nautilus 自己的 `OrderStateMachine`(执行核心) | 不可合并:一个改动会牵连另一个跑在完全不同的撮合语义上的系统 |
| 保护设计 | `InFlightBarrierError`:在途(`SUBMITTED`)禁止改撤,**不推给场所报错**,宁可拒绝调用方也不处理竞态 | `PENDING_CANCEL`/`PENDING_UPDATE`:允许过渡态,靠 venue 优先级消解竞态 | 两种都合法的取向,**不是同一概念的两种命名**——是两种不同的并发策略(见 §2) |
| 数据源 | `broker/paper.py:169,201` 内存撮合;三方 venue 状态经 `alpaca.py`/`ccxt_broker.py` 的显式表格窄化进来 | Rust 核心(`crates/model/src/enums.rs`),Python 层是 FFI 投影 | 不同构:我们的是内部聚合的内部聚合,Nautilus 是线上适配器聚合后再聚合一层 |
| FIX 对应 | 无声明对应关系 | 官方文档**仅**声明 `OrderType` 映射 FIX `OrdType<40>`,**从未声明** `OrderStatus` 源自 FIX `OrdStatus`(tag 39)(A.4,更正) | 不适用——两边都不是"复刻 FIX",谈不上谁该让位给谁 |

**结论:差异点非空且不可吸收 → 保留为两个显式命名的不同概念。** `order_state.py` 不是「第三套
状态词汇」(它 `from quant.core.types import OrderStatus`,是同一枚举上的转移机),但它**确实
重新实现了一台 Nautilus 自己已有的状态机**——这本该是要退的东西,只是理由要摆对:重复的是
**机器**,不是**词汇**,而这台机器的差异点(上表倒数第二行,`InFlightBarrierError` 的拒绝式
并发控制)恰恰是我们想保留的那部分,所以“机器”本身也不整体退役,见 §2 的裁决收窄。

### 1b. `to_nautilus_order_status` 映射表 vs 「同一件事有两套模型」的原始论断(ADR-0010 待推翻)

| 检验点 | 证据 |
|---|---|
| 是否只有 1 个生产调用点 | 是——`broker_exec_client.py:_order_status_report`,单向窄化(我们 7 态 → Nautilus 14 态子集投射),不是双向同步的两套模型 |
| 是否为 `dict.get` 静默默认 | 否——全量显式表 + `NotImplementedError` 兜底(`broker_exec_client.py:91-97`),`tests/execution/test_broker_exec_client.py::test_every_broker_order_status_maps_to_nautilus_with_no_silent_default` 用 `for status in OrderStatus` 遍历枚举做**完全性**测试,不是抽样 |
| 合并会耦合什么 | 「我们自己的规则」（`order_state.py` 的转移合法性判断）与「迁就 Nautilus 的翻译细节」——耦死后任一边改动都牵连另一边 |

**结论**:映射表**不是**「同一件事两套模型」的证据,是一个**跨系统单向窄化翻译**,和
`BaseBroker` 之于 Nautilus venue 桥同一个性质(翻译,不是重复)。ADR-0010 原文的这句论断
（"这张映射表的存在本身,就是「同一件事有两套模型」的证据"）**已被证否**,§4 给出更正后的
默认裁决。

### 1c. `LiveEngine.tick` vs Nautilus `LiveExecutionEngine` / `TradingNode` 的执行循环

见 §3 的专门差异表(结构更复杂,单列一节更清楚)。

---

## 2. 裁决一:`EXPIRED` 信息损失

### 现状(实证,不是推测)

- `src/quant/broker/alpaca.py:25`:`"expired": OrderStatus.CANCELED`
- `src/quant/broker/ccxt_broker.py:14`:`"expired": OrderStatus.CANCELED`
- **新增实证**(本票复核追加):`src/quant/broker/paper.py:201` —— 内存撮合的限价单
  到期(`limit_expire_marks` 触发且 `chase_on_expire=False`)同样落 `transition(order.status,
  OrderStatus.CANCELED)`。三处adapter(两个真实 venue + 一个内存撮合)**对称地**把「过期」
  记成「已撤」,paper/live 语义对称性一起裁,不是只修两个真 venue adapter。

「我们主动撤单」与「单子挂到超时」在账本里因此不可区分,而这两件事的诊断含义相反:前者是
我们的逻辑,后者是**我们的价格不可成交**。对 TCA / reconcile / drift 归因,这是把一个信号
直接抹掉;对 qs-y1na(Deribit 期权)尤其要命——期权到期是一等事件,不是撤单。

### Nautilus 能否原生做到

**能,原生就有。** `nautilus_trader.model.enums.OrderStatus.EXPIRED`(本地 1.221.0 实读确认,
枚举第 9 位,终态)是 Nautilus 14 态里的既有成员,`broker_exec_client.to_nautilus_order_status`
早就能把 `OrderStatus.EXPIRED` 投射过去——**唯一缺的是我们自己的 7 态里没有这个成员**,不是
Nautilus 端缺机制。这不是「删掉能否原生做到」的问题(它是我们自己的枚举缺员,不是平行抽象),
但既然本票要求单独裁决,答案是:**Nautilus 侧的终态词汇已经完整覆盖这个语义,我们只是没有
把自己的适配器接到它**。

### 代价(修复面完整踩点,非估算)

| 改动点 | 文件:行 | 内容 |
|---|---|---|
| 枚举 +1 成员 | `core/types.py:53-60` | `OrderStatus.EXPIRED = "expired"` |
| 转移机 TERMINAL +1 | `broker/order_state.py:18-20` | `TERMINAL` frozenset 加入 `EXPIRED`;`_ALLOWED` 表补目标态(`SUBMITTED`/`OPEN`/`PARTIAL` → `EXPIRED` 视 venue 语义而定,GTD 单可从任一 mutable 态过期) |
| Nautilus 映射表 +1 行(**强制**) | `execution/broker_exec_client.py:82-90` | `OrderStatus.EXPIRED: NautilusOrderStatus.EXPIRED` —— 不加会被 `tests/execution/test_broker_exec_client.py`(约 192-201 行)的完全性测试**当场炸掉**(`for status in OrderStatus: to_nautilus_order_status(status)`),这正是那张表的设计意图,不是意外的连锁失败 |
| Alpaca adapter | `broker/alpaca.py:25` | `"expired": OrderStatus.EXPIRED` |
| CCXT adapter | `broker/ccxt_broker.py:14` | `"expired": OrderStatus.EXPIRED` |
| Paper adapter(对称性,新增范围) | `broker/paper.py:201` | 过期分支从 `transition(order.status, OrderStatus.CANCELED)` 改为 `OrderStatus.EXPIRED`,与两个真 venue адapter 语义对齐 |
| 持久化(`trade_db.py`) | schema `:58-104`(`status TEXT NOT NULL`,**无 CHECK 约束**)、`_TERMINAL_STATUS` 元组 `:108-112`、`_STATE_RANK` 字典 `:119-127` | **不需要 schema 迁移**——列是自由 TEXT,新枚举值直接可写。只需把 `EXPIRED` 加入 `_TERMINAL_STATUS`(终态列表)和 `_STATE_RANK`(终态 rank=4,和 FILLED/CANCELED/REJECTED 同级,互不覆盖) |
| 测试(参数化用例) | `tests/broker/test_broker_adapters.py:74`(ccxt)、`:268`(alpaca) | 两处 `("expired", OrderStatus.CANCELED)` 参数改为 `("expired", OrderStatus.EXPIRED)` |
| 测试(枚举完全性) | `tests/execution/test_broker_exec_client.py` | 自动覆盖新成员(遍历 `for status in OrderStatus`),无需新增用例,只需映射表跟上 |

**行数级别**:6 个 src 文件各 1-3 行改动,2 个测试文件各 1 行参数改动,0 处 schema 迁移。
「大但有界」这个说法在这里甚至不成立——**这是小而有界**。

### 裁决:**补上 EXPIRED**

理由:
1. 信息损失是当下就在生效的缺陷,不是重构的副产品——TCA/reconcile/drift 归因需要区分「我方
   主动撤单」与「场所判定不可成交」,这条线目前被三处 adapter 对称地抹掉。
2. Nautilus 侧已有对应终态,唯一代价是我们自己 6 个文件的窄化表跟上,无持久化迁移负担。
3. 完全性测试(`test_every_broker_order_status_maps_to_nautilus_with_no_silent_default`)
   保证这次扩表不会引入 `dict.get` 式的静默默认,机制上不可能悄悄错误对账。

**行为变更,需独立执行票**(不在本票实现——本票零 src 改动)。见 §5 执行票。

**关键更正(架构负责人复核,采纳)**:qs-x8s7 的决策序列 replay 比对器对这个变更会
**trivially 零 diff**——它比较的是 `(时点, 目标权重)` 序列,发生在订单状态记账的**上游**
(`LiveEngine.tick` 决定交易多少,不决定 venue 事后怎么报告这笔单子的终态)。用它做验收是
**必要不充分**的:真正的回归面是**语义消费者**——每一处把 `order.status ==
OrderStatus.CANCELED` 读作「我们主动撤单」的下游(dashboard、TCA 归因、`trade_db` 过滤器、
任何 reconcile 报告)。执行票的验收必须写「语义消费者清单核查」,而不能只挂 replay 比对当
唯一证据。

---

## 3. 裁决二:`PENDING_CANCEL` / `PENDING_REPLACE`

### 现状

`order_state.py` 的 docstring 目前写「in-flight = SUBMITTED」,把两种不同的等待折叠了:
新单发出、场所还没 ack;以及**撤单/改单请求**发出、场所还没 ack。FIX 对两者有独立状态
(6 = Pending Cancel / E = Pending Replace),Nautilus 也有(`PENDING_CANCEL` /
`PENDING_UPDATE`,本地实读确认存在于 14 态列表)。

### 生产者复核(本票新增取证,推翻此前"值得排期"的默认倾向)

逐个检查仓内**全部**发起 cancel/modify 的路径:

| 路径 | 文件 | 机制 |
|---|---|---|
| `PaperBroker.cancel` | `broker/paper.py` | 同步:调用即在内存里把状态转成 `CANCELED`,无中间态窗口 |
| `PaperOptionsBroker.cancel` | `broker/paper_options.py` | 同上,同步内存撮合 |
| `BrokerExecutionClient._cancel_order` | `execution/broker_exec_client.py:334-353` | 同步请求-响应:`self._broker.cancel(...)` 后立即 `generate_order_canceled`,中间没有等待 venue 异步 ack 的窗口 |

**仓库里今天不存在任何 cancel→ack 的异步等待窗口。** `IN_FLIGHT` 常量(`order_state.py:12`)
只守 submit→ack 这一段,从未被要求守 cancel→ack,因为没有一条路径会在 cancel 请求发出后
还处于「已发未应答」的可观测状态——`BaseBroker.cancel()` 的契约本身就是同步返回。

真实的异步 cancel-ack 需求要等 qs-y1na 的 Deribit websocket 落地——那是第一个 cancel 请求
和其 ack 之间存在真实网络延迟窗口、且这段延迟内可能有别的事件插队的场所。

### Nautilus 能否原生做到

能——`PENDING_CANCEL` / `PENDING_UPDATE` 已经是 Nautilus 14 态里的既有成员,机制是**允许
过渡态存在,让后到的 venue 消息按时间戳/优先级消解竞态**。

### 代价(若扩)

枚举 +1-2 个成员;`_ALLOWED` 表重画(`PENDING_CANCEL` 需要从 `MUTABLE` 集合的每个态可达,
又要能回落到原态或转终态);映射表加 1-2 行；`paper.py`/`paper_options.py` 两处 cancel 路径
过一遍改造成两段式。**这个代价在没有生产者的情况下是纯投机支出。**

### 与 `InFlightBarrierError` 如何共存(裁决要求必须说清)

这不是「先扩态,`InFlightBarrierError` 自然废弃」的关系。两者是**两种都合理的并发控制取向**,
可以长期共存,分工如下:

- `InFlightBarrierError`(现状,submit→ack 窗口):**拒绝式**——在途订单的改撤请求直接在
  我们这一层被拒,从不发给场所碰运气。适合小规模自营:宁可让调用方重试,也不处理「场所收到
  改单但原单先成交」这类二义性。这个设计**不因为扩态而废弃**——submit→ack 这段窗口的策略
  依然是"拒绝",不变成"允许"。
- 若未来（Deribit websocket）出现 cancel→ack 的真实异步窗口,**新增的是一个平行的、独立
  管辖 cancel/modify 请求的准入闸**,而不是把 `IN_FLIGHT` 的定义从 `{SUBMITTED}` 扩成
  `{SUBMITTED, PENDING_CANCEL, PENDING_REPLACE}`——那样会把"新单未确认"和"撤单未确认"两个
  不同性质的等待强行塞进同一个屏障语义,复刻了 §1a 表格里已经论证过的"两个转移机耦合"错误。
  正确的形状是:`ensure_mutable`(submit 屏障)与一个新的 `ensure_cancelable`(cancel 屏障)
  分开存在,各自守自己的窗口。

### 裁决:**暂不扩态,写明触发条件**

理由:
1. **零生产者是最强的反对证据**——本票的反面判据要求「每条裁决必须带数字」,这里的数字是
   `0`:三条 cancel 路径全部同步,没有一条能观测到这个中间态。
2. 「扩了备着」违反差异表纪律:引入一个当前没有任何调用点能进入的状态,是给状态机添加
   死分支,而不是吸收一个真实差异。
3. **触发条件明确写下**,避免以后重新论证:**当第一个 cancel/modify 走异步请求-响应的
   venue 接入本仓(当前排期内是 qs-y1na 的 Deribit websocket)时**,扩态 + 新增
   `ensure_cancelable` 屏障成为该票的验收项之一,不需要再开一张独立的"评估要不要扩态"的
   调研票——评估已经在这里做完了,缺的只是生产者。

---

## 4. `core.types.Order` 本体 + 状态映射表:默认裁决复核

ADR-0010 原判「待审,疑似退」,依据是"映射表的存在本身就是两套模型的证据"。§1b 的差异表
已经证明这个依据不成立(单向窄化 + 完全性测试,不是双向同步的两套模型)。

`Order`(`core/types.py:63`,pydantic)带三个 TCA 价格(`decision_price` / `arrival_price` /
`avg_fill_price`,`:76-79`)——**Nautilus 的订单模型不提供这三个字段**,它们是本仓 TCA 归因
（`execution/tca.py`）的领域概念,不是"我们重新发明了 Nautilus 已有的东西"。`BaseBroker`
既然是 ADR-0010 定论的一等扩展点,它的订单类型就必须存在,`Order` 是这个扩展点的载体。

### 裁决:**保留**(确认 ADR-0010 的默认判断,推翻其错误依据)

理由(三条,§1b 已展开,此处汇总):
1. 职责正交——域内规则闸(`order_state.py`)vs 跨系统单向窄化翻译（映射表），合并会把两件
   独立演化的东西耦死。
2. 不存在"内部订单模型必须复刻 FIX"的行业标准；三层（FIX 线上协议 / Nautilus 内部聚合 /
   我们的内部聚合）天然不同构，不同构不等于错。
3. 映射表的全量显式 + `NotImplementedError` 兜底是优点，不是债——本票 §2 的 EXPIRED 修复
   正是靠这个完全性测试才能保证不会静默错误对账。

**需要新证据才能推翻**——本票没有发现这样的证据；相反，§2/§3 的两次深入复核（EXPIRED 的
真实信息损失、PENDING_CANCEL 的零生产者）都进一步印证了"翻译表是有意设计，不是历史遗留的
重复"这个结论。

---

## 5. 裁决三:`LiveEngine` 去留

### 现状数字(本票复核追加,取代此前"疑似重叠"的定性判断)

| 维度 | 数字 |
|---|---|
| 唯一生产执行缝的注释自述 | `scheduler/flows/daily.py:466`:`# Production path: BookSpec → LiveEngine.tick (same seam as papertrack)` |
| paper-track 复用同一引擎 | `papertrack/track.py:129`:`engine = LiveEngine(router, risk, min_trade_notional=spec.min_trade_notional)` |
| 调用面 | `execution/__init__.py:1,24`(公开导出)· `heartbeat.py:18,30`(cron 外循环)· `protections.py:28,177`(止血锁消费者)· `papertrack/track.py:37,129`· `scheduler/flows/daily.py:51,475,502,580,825`(4 处构造)· 3 个 `research/*_dryrun.py` |
| 测试 | 12 个测试文件直接引用(`tests/execution/test_live_engine.py` 等)+ `tests/integration/test_public_api.py:43` **断言 `"LiveEngine"` 在公开 API 面上** |
| `boot_reconcile.require_aligned_boot()` 调用点 | **0 处自动调用**——`LiveHeartbeat` 从不调它;仅 `tests/execution/test_live_dry_run_e2e.py:58,119` 显式手工调用。设计上是**手动 boot 步骤**,不是 tick 循环自动跑的一部分 |
| 当前 venue_mode | `papertrack/track.py`、`daily.py` 的全部构造点都钉死 `PaperBroker`(`venue_mode='paper'`)——对账权威冲突（下方）**今天不活跃**，真实 venue 上线前必须解决 |

### Nautilus 能否原生做到

**部分能,部分不能——逐项拆开,不整包搬**:

| LiveEngine 承载的闸 | Nautilus 是否原生覆盖 | 依据 |
|---|---|---|
| `rejected` 可见性(`engine.py:157`,注释 `:317` 记录 490 单里 250 单被拒无人报告的真钱事故) | **是,原生已有答案** | `backtest/book_engine.py:412-416` 的 `on_order_denied`/`on_order_rejected` 已被消费,证明 Nautilus 的事件流本来就区分 denied(我方配置/风控问题)与 rejected(场所拒绝),这正是 §1a 里论证过的、`BaseBroker` 路径此前**没有**的区分（A.3） |
| 可支付性裁剪（`_affordable_qty`,qs-8zjb 修复的第二个真钱 bug：全仓位买单因滑点超支被拒） | **否,本仓特有** | Nautilus 的 `RiskEngine` 做的是限额/自毁检查（fat-finger、最大名义），不做"根据账户现金反推可负担数量并整手取整"这类**下单前主动裁剪**；这是我们自己在 sizing 层的闸，Nautilus 没有对应机制 |
| Protections（cooldown / stoploss-guard / max-drawdown 止血锁，`protections.py`） | **否,原生真空** | 已实证（架构负责人 Nautilus 文档通读）：Nautilus `RiskEngine` 没有这三类"止血锁"概念。`ProtectionManager` 是**合法增值**，不是复刻 |
| heartbeat（cron 节奏） | 部分——Nautilus 有自己的 `TradingNode` 事件循环，但那是**由行情/定时器事件驱动**，不是"按外部 cron 节奏做一次全 book 目标权重 reconcile" | 见下方"两条执行路径"结构图，这正是分叉点 |
| boot reconcile 的**权威模型** | **否,策略相反** | Nautilus `LiveExecutionEngine` 启动对账默认 `generate_missing_orders=True`——**乐观**：自动生成 LIMIT 单抹平漂移。我们的 `boot_reconcile.py` 是 **fail-closed**：`BootReconcileHaltError`，漂移即 HALT，人工 `allow_drift=True` 才放行（`boot_reconcile.py:9-16`）。这不是"同一件事的两种写法"，是**两种相反的安全默认值**——谁是权威必须回答,见下 |
| AC 切片调度（`optimal_execution_trajectory`） | 可迁移但非必须——Nautilus 支持自定义 `ExecAlgorithm`（位于 Strategy→RiskEngine 之间，内建 TWAP），纯函数 `optimal_execution.py` 可以移植进去 | 是否迁移**跟随本节裁决**，不单独定 |

### 对账权威冲突——必须回答"谁是最终权威"

某个 venue 一旦同时具备"Nautilus 原生适配器"和"`BaseBroker` + 桥"两条接入方式时（例如未来
IB 既有原生 adapter 又可能被 `BaseBroker` 实现覆盖的过渡期），两套对账逻辑会**并存**：
Nautilus 的乐观自动补单 vs 我们的 fail-closed 人工放行。**不允许默默叠两层**——答案是:

**`boot_reconcile.require_aligned_boot()`（fail-closed）是唯一权威，Nautilus 原生的
`generate_missing_orders` 必须显式关闭（`generate_missing_orders=False`）。** 理由是
ADR-0008 的 15c3-5 出发点本来就是"漂移即停，人工确认"，这是本仓明确选择的更保守策略，
不是尚未来得及对齐的历史遗留；把这条线的权威让给"自动生成单子抹平差异"违反这个既有选择，
而不是简化它。这一点需要作为 `LiveEngine`/桥接层的**显式配置断言**（构造 Nautilus 执行
客户端时校验 `generate_missing_orders is False`,不一致则拒绝启动），而不是停留在文档约定。

### 两条执行路径的结构（兼容 qs-wnok 落地后的世界）

qs-wnok 引入的通用 `BookStrategy` 让"任何注册 book 直接驱动 Nautilus"——但它驱动的是
**Nautilus 自己的订单提交**（`Strategy.submit_order` 经 `RiskEngine`），不是调用
`LiveEngine.tick`。这意味着 qs-wnok 落地后，仓库里会**长期存在两条结构不同的执行路径**：

```
                    BookSpec(声明:universe/moments/成本/风控)
                              │
              ┌───────────────┴───────────────┐
              │                                │
     BookStrategy(qs-wnok)              LiveEngine.tick(现状)
     Nautilus TradingNode 事件驱动        cron/Prefect 节奏驱动
     Strategy.submit_order → RiskEngine  BrokerRouter.submit → RiskManager
     原生适配器 venue(IB/OKX/Binance)     BaseBroker + 桥 venue(Deribit/Alpaca)
     Nautilus 原生 reconciliation         boot_reconcile fail-closed(手动)
     （需 generate_missing_orders=False） ProtectionManager 止血锁
```

**这两条路径不收敛成一条，而是按 venue 能力分岔——这是既有的、合理的分叉，不是需要消除的
重复**：

- 走 Nautilus 原生适配器的 venue（IB/OKX/Binance）→ `BookStrategy` 直接驱动，**不需要**
  `LiveEngine`；
- 走 `BaseBroker` + 桥的 venue（Deribit/Alpaca，无原生适配器）→ 目前仍是 `LiveEngine.tick`
  的 cron reconcile,**不是** `BookStrategy`——`BrokerExecutionClient` 是一个 Nautilus
  `LiveExecutionClient`，理论上 `BookStrategy` 也可以经它驱动 `BaseBroker` venue，但这需要
  `BookStrategy` 本身先具备 `LiveEngine` 现在独有的三个闸（可支付性裁剪 / Protections /
  fail-closed boot reconcile）——**这些闸目前只活在 `LiveEngine` 里，qs-wnok 的 AC 完全没有
  提到迁移它们**。

### 迁移判据（什么条件下 LiveEngine 的哪个职责迁给谁）

| LiveEngine 的职责 | 迁移触发条件 | 迁去哪 |
|---|---|---|
| `rejected`/`denied` 可见性 | 当 `BaseBroker` venue 也经 `BookStrategy` 驱动时 | 已经在 Nautilus 事件流里（`on_order_denied`/`on_order_rejected`），迁移即"删除 `TickResult.rejected` 这份自制记录"——但**前提是** `BrokerExecutionClient._submit_order` 的 denied/rejected 事件生成路径（已存在，`broker_exec_client.py:275-325`）被证明覆盖了 `LiveEngine` 现有测试断言的全部场景 |
| 可支付性裁剪(`_affordable_qty`) | 当自定义 `RiskEngine`/`ExecAlgorithm` 里实现了等价的"根据账户现金裁剪并整手取整"逻辑 | 迁入自定义 Nautilus `RiskEngine` 插件或 `ExecAlgorithm`;在此之前**没有对应物**，不能迁 |
| Protections(cooldown/stoploss-guard/max-drawdown) | 同上——需要先有等价的 Nautilus 侧实现（原生真空，需新写） | 迁入自定义 `RiskEngine` 插件；`ProtectionManager` 当前是唯一实现，**没有收敛压力**（Nautilus 没有这个概念可以合并到） |
| boot reconcile 权威 | 当且仅当某 venue 同时被两条路径接入 | 见上——`require_aligned_boot` 保持权威，`generate_missing_orders=False` 是配置断言，不是职责转移 |
| AC 切片调度 | 跟随本节裁决——**当且仅当** `BaseBroker` venue 也整体迁移到 `BookStrategy` 驱动时才一并评估是否退给原生 `ExecAlgorithm` | 不单独定 |

### 裁决:**收窄为"本仓闸门层",不删；长期与 `BookStrategy` 并存，按 venue 能力分岔**

- **不裁"退役"**:`rejected` 可见性有 Nautilus 原生对应（可收窄——见迁移判据第一行），但
  可支付性裁剪与 Protections 是**原生真空**，删掉它们没有 Nautilus 机制可以承接，会直接
  复现 qs-8zjb 记录的两个真钱 bug。
- **不裁"维持现状不动"**:`rejected`/`denied` 的自制记录在 `BookStrategy` 覆盖到
  `BaseBroker` venue 之后是重复记账，届时应删除（见迁移判据），所以现状也不是终态。
- **裁"收窄 + 长期分岔并存"**:`LiveEngine` 瘦身到"`BaseBroker` venue 专用的本仓闸门层"
  （可支付性裁剪 + Protections + fail-closed boot reconcile 的 cron 驱动壳），随着走
  Nautilus 原生适配器的 venue 全部转向 `BookStrategy`，`LiveEngine` 的适用范围**收窄**
  （不是消失）到"Nautilus 没有原生适配器的 venue"这个子集——这恰好和 `BaseBroker` 本身
  的定位（ADR-0010:"Nautilus 永远不会覆盖所有场所"）同构：`LiveEngine` 是 `BaseBroker`
  venue 的执行壳,两者同生共死,不是各自独立的退役对象。
- `tests/integration/test_public_api.py:43` 的公开 API 断言**保持有效**——`LiveEngine`
  仍是公开面,只是文档/docstring 需要更新它的定位（从"当前唯一执行引擎"改为"`BaseBroker`
  venue 专用执行壳"）,这一步留给执行票,本票不动代码。
- **对账权威的显式断言**（`generate_missing_orders=False`）是本裁决产出的一条新发现,
  建议开独立执行票跟踪（当 `BookStrategy` 真正开始驱动某个同时有原生适配器候选的 venue
  时才会触发,当前不阻塞任何已排期工作,列入 §5 备忘,不单开票占位）。

---

## 6. 反面判据自查(收工前过一遍)

- 每条裁决都带了数字（调用点/行数/测试数/持久化列约束）——是。
- 「保留」的两条裁决（`Order`+映射表、`LiveEngine` 大部分职责）都写了理由，不是回避——是。
- 没有因为「Nautilus 14 态而我们 7 态」就自动判定要对齐——`EMULATED`/`RELEASED`/`TRIGGERED`
  明确排除；`PENDING_CANCEL`/`PENDING_REPLACE` 因零生产者暂不扩，不是因为"态少"。
- 合并结论前先过差异表（§1）——是,§1a/§1b 两张表在裁决之前完成。

## 7. 产出清单

1. 本文件。
2. ADR-0010 平行抽象清单表更新（见文件本身,"待审,疑似退" → 裁决结果 + 依据链接）。
3. 执行票:qs-df69-expired-status(见下,`bd create` 已开)——`EXPIRED` 补全,零设计歧义,
   验收=完全性测试 + 语义消费者清单核查(不是 replay 比对)。
4. `BaseBroker` 零改动;本票 `src/` 零改动。
