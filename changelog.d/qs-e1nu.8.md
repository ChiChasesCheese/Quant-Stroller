## 2026-08-09 · venue_mode 接进生产 book 路径 + 心跳保护 + 账户聚合 + clearance 加固(qs-e1nu.8,[#655](https://github.com/ChiChasesCheese/Quant-Stroller/pull/655))

- **修复(主项)**:ADR-0008 的**唯一** venue 开关在唯一的生产 book 例程上**不可达**。
  `scheduler/flows/daily._run_book_path`(`daily_flow(book=...)` 的全部实体)两个分支都直写
  `PaperBroker(...)`;`resolve_brokers` 在该模块的唯一触达点 `book_engine` 只被
  `rebalance_book` 的 `broker is None` 分支调用,而生产总是把自己 new 的 broker 传下去 ——
  于是把 `VENUE_MODE` 设成 `sandbox`/`live` 的操作员得到的不是拒绝、不是告警,而是**一次读起来
  完全成功的内存模拟成交**。装配改走新的 `_book_venue`:paper 由工厂给出模拟 venue、qs-1kr 快照
  照旧种回、具名豁免照旧;`sandbox`/`live` 不种快照、无豁免、必须 `require_aligned_boot` 的真
  clearance,且必须有 `trade_db_path`(「对着空气对完的账」与「从没对过账」是同一个主张)。
  拒绝一律以 `ok=False` 的 `RoutineResult` 回报而非抛出流程外 —— 抛出会跳过
  `publish_routine_alerts`,让漂移比 fail-closed 设计意图更不可见。
- **不变量**:paper 模式**逐位不变**。`tests/scheduler/test_daily_venue_mode.py` 用改动前那份装配
  逐字重建孪生体,跨两天(冷启 + 快照重建、mark 翻倍造成真实缩仓)比对 `TickResult` 的**每一个
  字段**(仅剔除 uuid4 的 `order.id` 与墙钟 `created_at`)、`TradeDB` 快照与订单流水。
- **变更**:`daily` 里**第三处也是最后一处**直构 `PaperBroker` —— NON-PROD SMA demo —— 也走开关
  (新 `demo_broker`):resolve 之后**硬拒**任何非 paper venue。demo 拿玩具信号下单,此前挡在它
  和真 venue 之间的只有「那一行写着 `PaperBroker(...)`」——那是关于**代码怎么写**的保证,不是
  关于**它跑在什么配置下**的保证。`place_paper_orders` 同时补上运行时 `isinstance` 检查:
  `boot_reconcile` 那份「五个豁免用户」清单管它叫「五个里最弱的一个」,正因为 `broker:
  PaperBroker` 只是个**注解**,而注解对运行时调用者不构成任何保证。
- **变更**:`place_book_orders` 对非 `PaperBroker` 的硬 `TypeError` 是把整条路径钉死在 paper 的
  那一行,收成 `BaseBroker` 检查 + `_venue_clearance`:非模拟 venue 必须携带 `require_reconciled`
  认可的 clearance —— **比原来的 isinstance 更强,不是更松**。`resolve_brokers` 新增
  `positions=`(只给模拟 venue 种持仓;对真 venue 硬拒 —— 真 venue 的持仓就是真相,拿本地状态
  去种它等于伪造 `boot_reconcile` 要检验的那个一致性)。
- **修复(clearance 加固,#649 复审 F4 移交)**:`assert clearance.reconciled` —— 本票被预告会写的
  那个自然拼法 —— 会放过三种「真的但是错的」clearance。三个洞一起关:(1) **per-mint token**
  (`_boot_seal._MintToken`):封印只证明「铸造发生过」,token 证明「铸的就是这几个值」,
  `dataclasses.replace` 改写出来的副本带着对不上的 token —— qs-e1nu.1 留下的 `known_limit`
  测试按当时的约定**反转**;`__post_init__` 与 `require_reconciled` 各查一次,因为
  `frozen=True, slots=True` 仍挡不住构造后的 `object.__setattr__`,那个只有读时检查抓得到。
  (2) **venue 绑定**用对象身份而非指纹字符串(两个 `PaperBroker` 的类名与 `name` 完全相同,
  字符串指纹会放行);token 持有 broker 对象,顺带消掉 `id()` 复用的隐患。(3) **新鲜度**:
  `cleared_at` 从此有人读,默认上限 24h —— 宽松是有理由的(跨整个交易时段的长驻会话合法地
  持有同一张),它要挡的是「上周对的账清今天第一单」。新增 `require_reconciled` /
  `BootClearanceError` / `DEFAULT_CLEARANCE_MAX_AGE`。
- **修复(#649 复审 F5 移交)**:「挂单」两个定义不对称。`BaseBroker.open_orders` 的 ABC docstring
  写的是 "resting / **in-flight** orders — the set startup boot-reconcile diffs against the local
  TradeDB",`CCXTBroker` 与 `TradeDB.open_orders` 都是「非终态」,**出格的是 `PaperBroker`**
  (只报 `OPEN`)。后果:一张停在 `SUBMITTED` 等 ack 的 LIMIT 单,本地记为在途、venue 侧不报,
  被判成 `missing_venue_orders` —— 为一张**就躺在这个 broker 自己 dict 里**的单每 tick 假 HALT
  (上 `ExecutionPolicy` 或两书共用 `trade_db_path` 之日起)。`PaperBroker.open_orders` 收敛到
  非终态;「能不能撤」是另一个问题,由在途屏障回答 —— `quant kill` 现在**看得见**这张在途单
  并如实报「撤不掉」,严格优于此前的看不见。
- **修复**:`TradeDB.open_orders(book=...)` —— qs-offm 给了 `book` 列却没给读侧过滤,共用一个
  sqlite 的两本书互相把对方的在途单读成自己的漂移。过滤保留 **NULL 归属行**,这半边才是承重的:
  qs-offm 的裁决是 NULL 诚实表示「无归属」(迁移前的行,或 `LiveHeartbeat` 这类不知道自己属于
  哪本书的通用驱动),而 `book = ?` 会恰好滤掉最可能是真孤儿的那些行 —— 把一道靠多疑吃饭的闸
  自己的输入收窄。把别人的单**留进来**是安全的,把无主的单**滤出去**不是。
- **修复**:`execution/heartbeat.py` 直调 `engine.tick`,于是唯一为长驻实盘进程准备的驱动器,
  是唯一前面没有 `ProtectionManager` 的驱动器(papertrack 与 daily 两条路径都走
  `protected_tick`)—— 同一个引擎,换个循环就少一层保护。`LiveHeartbeat` 新增 `protections=`,
  走 `protected_tick`;保护所需的权益历史读写 `TradeDB`(qs-84th 的家)—— 只读不写的 manager
  是「接上了但不起作用」,正是 qs-84th 在 book 路径上抓到的形状。默认 `None` 下 tick 与
  TradeDB 内容与改前一致。`protected_tick` 新增 `locked=`:调用方的锁集与 manager 的锁集取
  **并集**,两者都是为了阻止敞口上升,fail-closed 合并是唯一不会让其中一个悄悄失效的合并方式。
- **修复**:`BrokerRouter.account()` 跨币种静默相加、`currency` 最后写者赢 —— USD + JPY 得到一个
  数值加总、币种随机的 `Account`,而 `LiveEngine.tick`(每个目标的名义金额)与 `RiskManager`
  (敞口百分比)都拿它算数。同币种聚合照旧,异币种抛 `MixedCurrencyAccountError`:**换算需要
  汇率,汇率需要来源和 as-of**,在 broker router 这层现编一个等于把未经审计的价格放进 sizing
  路径。跨币种的书应当一个币种一个 router(或在本缝之上加换算层)—— 显式拒绝把这个选择摆到
  台面上,而不是藏进一个数里。
- **新增**:HALT 日的 flow 级信号。boot-reconcile HALT 此前只落在 `book-rebalance` 一条
  `RoutineResult` 上,Prefect run 仍以 Completed 结束 —— 值班看 flow 状态是绿的,必须**已经知道**
  要去 grep 告警 JSONL。新增 `summarize_trading_failures`:交易半场失败时追加一条
  `flow-summary`(ERROR 级,进控制台/JSONL/webhook)+ flow 级 `logger.error`。正常日**不追加
  任何东西**,绿色日的返回值与告警流与改前逐字一致。**Prefect 状态语义默认不改**,理由写在函数
  docstring 里:(1) 返回 `list[RoutineResult]` 是全仓调用方和测试依赖的契约;(2) 该失败已经
  fail-closed(一单未发),红色 flow 状态是**告警偏好**而非安全属性。想要红灯的部署设
  `raise_on_trading_failure=True`,在**告警发布之后**抛 `TradingHaltedError`。
- **独立复审(#655)后的修补**:(1) sma_demo 分支里 `demo_broker` 的拒绝原先**抛出** `daily_flow`,
  于是它成了本 flow 里**唯一到不了告警流**的结局 —— 正是本碎片替 book 路径否掉的那条(抛出
  跳过 `publish_routine_alerts`)。改为同款「回报不抛出」,并入 `flow-summary`。(2) 金标的
  `_comparable` 原先还悄悄 pop 掉 `arrival_price`,与「仅剔除 id 与 created_at」的说法不符;
  复审证明该 pop 不必要,而 `arrival_price` 恰是 `Order` 上唯一会被 venue 构造改动的执行质量
  字段 —— 最不该静默丢的那个,已删。(3)「真 venue 绝不种本地持仓」此前只在**工厂**上有测,
  **调用点**没有:给非 paper 分支加 `positions=` 能让全套测试保持绿(stub 吞 `**kw` 看不见),
  而运行时首次 live(`snap_positions=None`)恰好静默过船 —— 现在断言在**入参**上。
  (4) `_MintToken` 自身可变且经 `clearance._token` 可达,honest-limits 补一条:它把伪造从
  「一行 `dataclasses.replace`(看起来像普通库用法)」变成「对私有字段做蓄意手术」,那是评审
  能不能漏掉的真实差别,**不是**防篡改。
- 探针:`tests/probes/test_qs_e1nu_8.py` —— 九条缺陷主张 + 九条阳性对照(红版在提交历史里,
  修复后全部转绿并留作常绿回归守卫)。阳性对照守住两个方向:paper 模式下这条路径确实会成交
  (否则「没成交」是同义反复),以及 venue 手上真没有的本地在途单必须**仍然**算漂移。
