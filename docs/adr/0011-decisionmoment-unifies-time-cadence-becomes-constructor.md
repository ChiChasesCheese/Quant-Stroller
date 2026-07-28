# ADR-0011 · DecisionMoment 统一为唯一时间原语,Cadence 降为构造器

**状态** 已接受 · **日期** 2026-07-28 · **承接** ADR-0010(平行抽象审查留下的判据「同一件事两套
模型」)· 详细设计 `docs/superpowers/specs/2026-07-28-moment-primitive-unification.md`

## 背景

ADR-0010 审平行抽象时,把「同一件事两套模型」标成该退役的信号(`core.types.Order` 状态映射表)。
同一句判断,原封不动地适用于**时间**——只是当时没人指出来:

- **`src/quant/strategy/contract.py`**(2026-07-28 随生命周期契约新落地):`SessionAnchor`
  只有 `OPEN`/`CLOSE`(`:76-77`);`DecisionMoment.at` 是单个 `dt.time`(`:86`);`next_utc()`
  硬编码 `+= timedelta(days=1)`(`:97`)→ 日频是唯一能表达的周期;无 session 的市场(如
  `crypto.spot`)直接抛错(`:113-118`)。
- **`src/quant/core/cadence.py`**(qs-lve.12,更早落地):`Cadence{DAILY,MINUTE,SECOND,TICK}`
  (`:72-78`)、`CadencePlan`(`:259-300`);`BookSpec.cadence`(`papertrack/spec.py:156`)已接线。
- `contract.py` **从未引用过 `Cadence`**,`cadence.py` 也不知道 `DecisionMoment` 存在。两套
  模型各自完整、各自被测试钉死,互不知道对方。
- **`BookSpec` 根本没有 `moments` 字段**:`moments_of` 里 `getattr(spec, "moments", None)`
  (`contract.py:140`)恒为 `None`,两个注册 book(`overnight_etf`/`us_diversified`,
  `papertrack/books.py:154-155`)全部走 `mark_fields` fallback。声明式路径存在,消费者是零。

完整取证 + 一条本票核查中新发现的潜伏问题(`ENTRY_INSET`/`EXIT_INSET` 被硬编码进共享构造器,
而不是书自己声明)见设计 spec §1。

**为什么「多套实现共存」不是一个可以容忍的卫生问题,而是一个监管级已实证的风险类别**:
Knight Capital 2012 年 4.4 亿美元事故的 SEC 处罚令(<https://www.sec.gov/newsroom/press-releases/2013-222>)
记录的技术事实是:2005 年复用了一个已有订单路由标志位去激活新功能,2003 年停用的旧代码路径
留在生产环境**九年**未清理;2012 年一次只推到 8 台服务器中的 7 台,第 8 台上那条死代码路径被
重新激活,酿成事故。这不是"AI agent 会挑错一套"式的直觉担忧,是监管调查实证过的后果类别——
本仓两套时间模型 + `overnight_etf.py` 里已确认是死代码的 `next_fire_utc`/`_EXCHANGE_TZ`
(设计 spec §4 Q5),是同一种风险的早期形态。

## 合并是否成立:判据与结论(不是预设结论)

Sandi Metz《The Wrong Abstraction》(<https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction>)
与 false-abstraction antipattern(<https://mortoray.com/the-false-abstraction-antipattern/>)的
共同判据:**错误的抽象比重复更糟**。本票因此先做差异对照,把「统一」当作需要被证明成立的结论,
不是预设结论(设计 spec §2 有完整的两张差异表,此处只摘结论):

- **模型 A(`SessionAnchor`/`DecisionMoment`)vs 模型 B(`Cadence`/`CadencePlan`)**:6 个可比对
  维度里 5 个严格可吸收进「`moments` 声明 + 市场日历」这一个入参(其中 3 个是**严格推广**,
  覆盖了旧模型表达不了的形状,如「每 5 分钟」);第 6 个(「动作节奏」与「数据分辨率」是否总是
  同一件事)是一个记录在案但暂不处理的理论差异——零个真实 book 触碰它,按三次法则不预先拆分。
  **→ 合并成立。**
- **统一后 `DecisionMoment` 内部,三种具体形状**:核实 `nautilus_trader==1.221.0` 的 `Clock`
  API 后发现 `SessionMoment`/`PeriodicMoment` 在每个维度(触发机制、`next_utc()` 是否有意义、
  能否被 `VectorEngine` 求值、能否单独算出年化因子)上完全一致(同属定时器型),`EventMoment`
  在每个维度上都不同(反应型,`next_utc()` 无意义、无法被研究闸原生求值、需要 throttle)。
  **→ 前两者合并成立,`EventMoment` 不能被强行塞进同一套实现路径**——正确的结构是两层:
  `DecisionMoment = TimerMoment(SessionMoment | PeriodicMoment) | EventMoment`,声明层统一
  (`BookSpec.moments` 只需要"枚举时点,不管形状"),**实现层("怎么变成一次调度动作")按
  `TimerMoment`/`EventMoment` 显式分叉,不假装统一**——这与本仓四个 ABC 缝(`DataSource`/
  `Factor`/`Strategy`/`BaseBroker`)"一个声明式接口、多种实现策略"的既有模式一致,不是新发明。

## 决定

1. **`DecisionMoment` 成为唯一时间原语的声明层**,两层结构:
   - `TimerMoment`(定时器型,`next_utc()` 有意义,直接编译到 Nautilus `Clock.set_timer`/
     `set_time_alert`):
     - `SessionMoment(anchor, inset)` —— 现状的直接搬迁,行为不变;`inset` 从"由 anchor 反推"
       改为该 moment 自己声明的字段(修复设计 spec §1 第四条证据的潜伏问题)。
     - `PeriodicMoment(every, within)` —— 新增,`within: "session" | "24x7"`,让 crypto 一类
       无开盘/收盘的市场有路可走。
   - `EventMoment(on, throttle)` —— 反应型,不经过 `Clock`,编译到订阅(`on_quote_tick`/
     `on_trade_tick`)+ 一个应用 `throttle` 的回调;`throttle` **必填**(理由见下)。
2. **`Cadence` 降为 `DecisionMoment` 的构造器,不再是平行概念。** `Cadence.MINUTE` 展开成
   `(PeriodicMoment(every=1min, within="session"),)`;`CadencePlan` 的四个推导(`engine_path`/
   `bar_freq`/`session_aware`/`periods_per_year`)保留,但推广成 `moments` 类型组合 + 市场日历
   的函数(不再是脱离 `moments` 单独声明、单独漂移的字段),而且这个推广**严格覆盖**旧的四档
   查表——旧 `Cadence.MINUTE` 硬编码=1 分钟,表达不了 qs-uci7 需要的「每 5 分钟」,新公式可以。
3. **`BookSpec.moments` 升为一等字段;`mark_fields` 降为派生属性**,仅在 book 只用
   `SessionMoment` 时有定义(`PeriodicMoment`/`EventMoment` 无法唯一对应到一个 OHLC bar 字段
   ——诚实的能力边界,不是回退)。
4. **moment 编译到 Nautilus 既有原语,不是新调度器。** `SessionMoment`/`PeriodicMoment` 直接
   映射到一次 `Clock.set_timer(...)` 调用(`PeriodicMoment(within="session")` 的 `stop_time`
   参数让 session 窗口裁剪由 Clock 原生完成,执行层不必再实现一遍 RTH 遮罩);`EventMoment`
   映射到「订阅 + 节流回调」,节流**机制**可借 `nautilus_trader.common.component.Throttler`
   (通用消息限速原语,本票核实签名后确认非订单/请求专属),节流**策略**无先例可抄,需自研。
   这一层的声明式设计有业界对照(LEAN `Schedule.On(DateRules, TimeRules, callback)`——本票
   fetch 核实;zipline `schedule_function(date_rule, time_rule)`),**但 Nautilus 本身没有这层
   抽象**,只有底层 `Clock` 原语——所以这是给 Nautilus 补一层业界已验证过的声明式外壳,不是
   重复造轮子。

## 研究闸在 tick 尺度上的实测(本票的核心数字)

ADR-0010 记录 VectorEngine 5.6ms(20 标的×5 折)vs NautilusEngine 417ms(1 标的)= 74x,那个
数字定下了「研究闸永远留在 VectorEngine」。本票用受控合成数据(20 标的、5/20 均线交叉信号,
行数从 2.5k 推到 500k/标的,约等于一只活跃美股一天的逐笔量级)独立测了这个比值随数据量的
变化趋势(CPython 3.11.5,`nautilus-trader==1.221.0`,`uv run python /tmp/moment_tick_bench.py`
——脚本未提交,是一次性测量,输出照抄):

| 数据量/标的 | VectorEngine(20 标的,5 折) | NautilusEngine(1 标的) | 比值 |
|---|---|---|---|
| 2,500(日频等价) | 11.08ms | 106.30ms | 9.6x |
| 25,000(分钟等价×10) | 39.59ms | 860.44ms | 21.7x |
| 100,000(秒等价×40) | 138.58ms | 3,938.12ms | 28.4x |
| 500,000(tick 等价×200) | 649.90ms | 36,991.19ms | 56.9x |

**比值不是常数,是随数据量单调恶化的**——200 倍的行数让比值恶化了约 6 倍;`NautilusEngine` 单次
`.run()` 的耗时是超线性的(200 倍行数慢了 348 倍),`VectorEngine` 接近线性(慢了 59 倍)。
换算成研究闸的实际预算:2000 次诚实 trial(CONTEXT.md「诚实 N」的典型量级),`VectorEngine` 在
500k 行/标的的尺度上覆盖全部 20 个标的总共 ≈22 分钟;`NautilusEngine` 跑同样次数但只覆盖 1 个
标的要 ≈5.7 小时,覆盖全部 20 个标的要 ≈114 小时——**研究闸在 tick 数据量上跑不动,不是慢一点**。
方法论边界(合成数据把"一行"当 event 数量代理,不含真实逐笔的乱序/部分成交/撤单重发)使这组
数字对 `NautilusEngine` 是**保守**估计——真实 tick 只会更贵,不会更便宜。完整方法与更细的分档
见设计 spec §4 Q1。

**结论**:tick 原生支持只到执行/实盘层(`NautilusEngine`/未来的 `TradingNode`),**永不到研究
闸**——这不是本票新立场,是 ADR-0010「不把研究闸并进 Nautilus」的既有立场在 tick 尺度上的
具体代价。直接推论:`VectorEngine` 没有 `EventMoment` 的原生求值路径,只能把
`EventMoment(throttle=Δ)` 当 `PeriodicMoment(every=Δ)` 重采样求值——`throttle=None`(逐 tick)
按定义没有向量化近似,研究闸无法定价,所以 `EventMoment.throttle` 设计为**必填**,不允许一本
研究闸测不了的书悄悄进 `BOOK_REGISTRY`。

## 后果

**正面**

- 一个声明层,不是两个——加一档频率(分钟/秒/tick)不再需要同时改两套互不知道对方的模型,而且
  新的 `PeriodicMoment(every=Δ)` 严格覆盖旧 4 档查表表达不了的形状(如「每 5 分钟」)。
- crypto 24x7 一类无 session 市场第一次有路可走(`PeriodicMoment(within="24x7")`),不用再
  伪造一个假的开盘/收盘时刻。
- **`SessionMoment`/`PeriodicMoment` 的接线工作量比"设计一套新模型"小一个量级**:
  `overnight_etf.py:107-115` 今天已经在调 `clock.set_timer(interval=timedelta(days=1),
  start_time=moment.next_utc(), ...)`,真实改动是把字面量 `interval` 换成 `moment.interval`
  属性(`SessionMoment` 恒为一天,`PeriodicMoment` 为 `every`)——不是从零造调度器。
- `PeriodicMoment(within="session")` 的 session 窗口裁剪由 `Clock.set_timer` 的 `stop_time`
  原生完成,执行层不必重新实现一遍 RTH 遮罩逻辑。
- 顺带修掉一个潜伏 bug:`ENTRY_INSET`/`EXIT_INSET` 从"由 anchor 反推"的隐藏表,变成
  `SessionMoment` 自己声明的字段——今天只有 `overnight_etf_book` 的方向恰好不触发这个洞,
  下一本"开盘买、收盘卖"的日内书会拿到反的 inset。
- `overnight_etf.py:44`/`:41` 的 `next_fire_utc`/`_EXCHANGE_TZ` 两处重复经核查**已是死代码**
  (零调用方),合一之后是纯删除,不是迁移。

**负面 / 风险**

- **`EventMoment` 的分钟/tick 成本模型还没有**(`qs-uci7` 待办)。合一让"声明一个分钟/tick 级
  moment"在语法上变得可能,但语义上过不了闸——这是一个必须显式挂着、不能被"接上线了"的
  表象掩盖的待办闸(设计 spec §4 Q4)。任何 `EventMoment` 书在成本模型分钟档落地前不应被
  认为过了研究闸。
- **`throttle` 的节流策略无先例可抄**:机制可借 `Throttler`,但"纯时间窗 vs 叠加价格变化量
  阈值"是我们自己要定的业务判断,验收判据需要自研,不是照搬 Nautilus 或行业惯例就能定案。
- **Nautilus 不是流处理系统,没有 watermark / 允许迟到机制**——迟到数据这一层若未来需要,
  必须自建,借不到 Nautilus 的能力(设计 spec §8)。
- **迁移风险**:两个注册 book 今天全走 `mark_fields` fallback,合一要求它们改声明
  `moments`。安全网是 `qs-x8s7`(决策序列 replay + 比对器)——`moments_of` 输出必须逐条不变,
  这是后续实现票(`qs-ohjv`)的硬验收,不是本票的验收(本票只写设计)。
- **`BookSpec.mark_fields` 的适用范围收缩**:纯周期/事件书没有 `mark_fields` 可派生,
  `VectorEngine` 直接拒绝它们(除非按 `throttle`/`every` 重采样近似)。这是诚实的能力边界,
  但意味着"这本书能不能跑在日频 replay 上"从"总是能"变成"取决于声明的 moment 类型"。
- **一个记录在案但本票不解决的理论差异**:「动作节奏」(moment 声明的是什么时候要重新决策)
  与「数据分辨率」(cadence 历史上还隐含描述了驱动决策的数据颗粒度)在今天两个注册 book 上
  恰好重合,但理论上可以分离(一本书按收盘决策一次,内部却用分钟 bar 算执行价参考)。按三次
  法则不预先拆分,但若未来出现需要拆开的 book,应作为独立字段处理,不要塞进 `moments`。

## 明确不做

- **不实现代码。** 本票(qs-r03j)交付 ADR + 设计 spec + `CONTEXT.md` 术语;
  `SessionMoment`/`PeriodicMoment`/`EventMoment`/`BookSpec.moments` 的落地是 `qs-ohjv` 与后续
  实现票的范围。
- **不解决分钟/tick 成本模型。** `qs-uci7` 已声明"成本模型先于时点扩展",本 ADR 只把它钉成
  `EventMoment` 落地前必须先过的闸,不在本票内解决。
- **不引第三个引擎。** 呼应 ADR-0010:`EventMoment` 走 `NautilusEngine`/`TradingNode`,不会
  催生介于 `VectorEngine`/`NautilusEngine` 之间的新执行路径。
- **不给 `EventMoment` 接线细节。** `subscribe_quote_ticks` 回调里怎么应用 `Throttler`、节流
  状态存哪——那是把设计变成代码时的实现票范围,本票只钉死语义(`throttle` 必填、机制可借
  `Throttler`)。
- **不解决迟到数据 / watermark 语义。** Nautilus 借不到,需要独立方案,不在本票范围。
- **不预先拆分「数据分辨率」与「动作节奏」。** 零个真实 book 需要,按三次法则暂不处理。
- **不把 as-of/知晓时刻纳入 `DecisionMoment`。** 这个维度已经由 `WeightFn(panel, asof,
  field)` 的 `asof` 参数(`papertrack/spec.py:24-26`)+ `assert_causal` 正交地承载,重复建模
  会重新制造一次"两个问题共用一个变量"的耦合——本票开篇要拆的正是这类耦合。

## 参考

- ADR-0010 · `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md` §1/§4
- `docs/superpowers/specs/2026-07-28-moment-primitive-unification.md`(本决定的完整取证、两张
  差异对照表、五问逐条作答)
- `src/quant/strategy/contract.py`、`src/quant/core/cadence.py`、
  `src/quant/papertrack/spec.py`、`src/quant/strategy/overnight_etf.py`
- Sandi Metz,《The Wrong Abstraction》· False Abstraction Antipattern · SEC Knight Capital
  处罚令(<https://www.sec.gov/newsroom/press-releases/2013-222>)· LEAN `Schedule.On` ·
  zipline `schedule_function` · `nautilus_trader==1.221.0` `Clock`/`Throttler`/
  `DataEngineConfig`/`BarDataWrangler`(引用与核实方式见设计 spec 参考节)
