# 时点原语合一:DecisionMoment 表达 session / 周期 / tick,Cadence 降为构造器(设计)

**日期** 2026-07-28 · **状态** 提议 · **来源** qs-r03j,承接
`docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md` §1 点名但未修的根因
「频率是形状而非参数」· 决定记录见 `docs/adr/0011-*.md`

## 0. 这张设计票要解决什么

`docs/adr/0010-*.md` 审平行抽象时留了一句判断给 `core.types.Order` 状态映射表:「同一件事有两套
模型」是该退役的信号。同一句判断,原封不动地适用于本仓的**时间**——只是没人在 ADR-0010 里把它
指出来。这张票把它指出来,并把去留钉死成一份可实现的设计。

**但「合并」本身是一个要被怀疑的动作,不是默认正确的动作。** Sandi Metz《The Wrong
Abstraction》(RailsConf 2014,<https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction>)与
false-abstraction antipattern(<https://mortoray.com/the-false-abstraction-antipattern/>)的共同
判据是:**错误的抽象比重复更糟**——只见过一个真实实现就强行抽接口,第二个「看起来差不多但不
完全一样」的场景出现时,抽象要么被拧成参数堆,要么把不合适的东西硬塞进来。本设计因此**先做
差异对照**(§2),把「合并」当作需要被证明成立的结论,不是预设的结论——如果差异表指向「应该是
两个概念」,那同样是一份合格的设计,并不比强行统一差。

## 1. 取证:两套时间模型,彼此零引用

**模型 A —— `src/quant/strategy/contract.py`**(2026-07-28 随生命周期契约新落地)

- `SessionAnchor(StrEnum)`(`:58`)只有两个成员:`OPEN`(`:76`)、`CLOSE`(`:77`)。
  `tests/strategy/test_moment_primitive.py:34` 把这一点钉死了(`{a.value for a in SessionAnchor}
  == {"open", "close"}`)。
- `DecisionMoment.at` 是**单个** `dt.time`(`:86`);`next_utc()`(`:89-98`)硬编码
  `fire += dt.timedelta(days=1)`(`:97`)——**日频是唯一能表达的周期**,分钟/秒/tick 无处安放。
- `moments_from_anchors`(`:106-130`)只有 `if anchor is SessionAnchor.OPEN: ... else: ...`
  两分支(`:126-129`),没有「每 N 分钟」「每一笔 tick」的构造路径。
- 无 session 的市场(`crypto.spot` 只声明 `session: {timezone: UTC}`,没有
  `regular_open`/`regular_close`——见 `config/markets/crypto_spot.yaml`)直接抛 `ValueError`
  (`:113-118`),`tests/strategy/test_moment_primitive.py` 的
  `test_an_anchor_the_market_cannot_place_is_refused` 把这一点也钉死了。

**模型 B —— `src/quant/core/cadence.py`**(qs-lve.12,更早落地)

- `Cadence(StrEnum)`(`:72-78`)成员 `DAILY`/`MINUTE`/`SECOND`/`TICK`;`CadencePlan`(`:259-300`)
  把 cadence 解析成 `engine_path` / `bar_freq` / `session_aware` / `periods_per_year` 四件事一次定。
- `BookSpec.cadence`(`src/quant/papertrack/spec.py:156`)+ `resolved_cadence`(`:165`)/
  `cadence_plan`(`:170`)**都已存在并接了线**(`CadencePlan.resolve`)。

`contract.py` **从未 import 过 `quant.core.cadence` 的任何东西**,`cadence.py` 也不知道
`DecisionMoment` 存在。两套模型各自完整、各自被测试钉死、互不知道对方——这不是「还没顾上接」,
是两条独立长成的产品线,分别对了一半。

**第三条取证:`BookSpec` 根本没有 `moments` 字段。**

`moments_of`(`contract.py:133-151`)里 `getattr(spec, "moments", None)`(`:140`)在今天的
`BookSpec`(`src/quant/papertrack/spec.py:105-231`,字段列表见 `:142-156`)上**恒为 `None`**——
`moments` 不在字段列表里。于是每个 book 都落到 `mark_fields` fallback(`:143-151`)。声明式路径
(`moments_from_anchors` 直接构造)在代码里完整存在,**消费者是零**:两个注册 book
(`src/quant/papertrack/books.py:154-155` 的 `overnight_etf` / `us_diversified`)全部走
`mark_fields` 推导,没有一个直接声明 `moments`。

**第四条取证(本票核查中新发现,不在原始取证里,但直接支持本设计的方向):`ENTRY_INSET` /
`EXIT_INSET` 的映射被硬编码进了共享构造器,而不是书自己的声明。**

`moments_from_anchors`(`contract.py:126-129`)无条件地把 `SessionAnchor.OPEN` 映射到
`EXIT_INSET`、`CLOSE` 映射到 `ENTRY_INSET`——也就是把「收盘是入场、开盘是离场」这个**特定书的
方向假设**(close→open 隔夜持仓,`overnight_etf_book` 的 `weights()` 里 `field == "open":
return {}`,`src/quant/papertrack/books.py:100-101`)焊进了对**任何**书、**任何**市场都通用的
原语构造函数里。今天两个注册 book 恰好都符合这个方向(`us_diversified` 只用 `CLOSE`,不触发
歧义;`overnight_etf` 恰好是 close→open),所以没有测试暴露它。但一本「开盘买入、收盘卖出」的
日内书(qs-uci7 要做的分钟策略最可能长这样)会拿到**反的** inset。详见 §6。

## 2. 合并是否成立:两张差异对照表

### 表一:模型 A(SessionAnchor/DecisionMoment)vs 模型 B(Cadence/CadencePlan)

| 维度 | 模型 A 说的是 | 模型 B 说的是 | 能否吸收进「moments 声明 + 市场日历」这一个入参? |
|---|---|---|---|
| 回答的问题 | 「在哪个具体墙钟时刻触发」(instant 级) | 「这本书的数据/决策处于频率阶梯哪一档」(分类级) | 部分——见下方「未吸收项」 |
| `engine_path`(cron 还是 event-driven) | 不涉及 | `DAILY→RECONCILE_TICK,else→EVENT_DRIVEN`(`cadence.py:145-156`) | **能**,且在两个真实 book 上验证一致:全 `SessionMoment`→`RECONCILE_TICK`。`overnight_etf`(2 个 `SessionMoment`,open+close)今天继承市场 yaml `cadence: daily`→`RECONCILE_TICK`;新规则同样给 `RECONCILE_TICK`(全 `SessionMoment`)。`us_diversified`(1 个 `SessionMoment(CLOSE)`)同样吻合。 |
| `periods_per_year`(年化因子) | 不涉及 | 4 档固定查表(`cadence.py:190-201`) | **能,且是严格推广**:`SessionMoment`-only 沿用 `daily_periods_per_year`;`PeriodicMoment(every=Δ)` 把 `trading_minutes_per_year(calendar)` 推广成 `×(60s/Δ_seconds)` 的连续公式(今天 `minute`/`second` 两档的 `×60` 关系,`cadence.py:201`,正是这条公式在两点上的特例)——**新公式还额外支持了旧 4 档表达不了的「每 5 分钟」**(`Cadence.MINUTE` 硬编码=1 分钟,`_BAR_FREQ`,`cadence.py:60-65`,没有「每 N 分钟」的形状,而这正是 qs-uci7 自己取证里明确要的);`EventMoment`→无解,`raise`(与今天 `TICK` 档 `CadenceAnnualizationError` 的既有判断——「ticks arrive irregularly」——完全一致)。 |
| `session_aware`(是否遮蔽跨 session 收益) | 不涉及 | `cadence.is_intraday`(非 DAILY 即 True,`:159-165`) | **能**:`PeriodicMoment`/`EventMoment` 且市场非 24x7 时为 True;24x7 时遮蔽本就是 no-op(`session_returns` 文档自述"market-agnostic: a no-op for 24/7 series",`engine.py:60`)。 |
| `bar_freq`(`time_bars` 重采样频率) | 不涉及 | 固定查表(`:60-65`) | **能,且是严格推广**:`PeriodicMoment(every=Δ)` 的 pandas freq 字符串由 `Δ` 直接构造,不再局限于表里的四个值。 |
| 市场级默认档位(`config/markets/*.yaml` 的 `cadence:` 键) | 不涉及 | 未声明 book 覆盖时的默认值(`market_cadence`,`:204-209`) | **能**:降级成语法糖——yaml `cadence: minute` 展开成该市场默认 book 在无 `moments` 覆盖时得到 `(PeriodicMoment(every=1min, within="session"),)`;这是「聚合默认值机制」,不是独立的时间语义,可以照搬。 |
| **未吸收项:「动作节奏」与「数据分辨率」是否总是同一件事** | `moments` 描述**动作发生的时刻**(这本书什么时候要重新算/要下单) | `cadence`/`periods_per_year`/`bar_freq` 描述的其实是**驱动决策的数据颗粒度**(用于年化和 session 遮蔽) | **理论上不总能吸收**——`overnight_etf` 恰好是两者重合的例子(2 个动作点,但都建立在同一根**日线**上,`EnginePath` 仍是 `RECONCILE_TICK`);可以构造一个反例:一本书只在收盘决策一次(1 个 `SessionMoment`),但内部用分钟 bar 算一个更精细的执行价参考(数据分辨率细,动作节奏粗)。**今天零个注册 book 触碰这个反例**——按 Sandi Metz 同一篇文章隐含的「三次法则」(见过三次相似形状才抽象,而不是为想象中的第三个例子预先设计),不预先拆分「数据分辨率」为独立字段,而是把「动作节奏与数据分辨率重合」记成一条**显式的、写在这里的简化假设**,不是悄悄吸收掉的差异。若未来真的出现需要拆开的 book,那是触发拆分的第三个例子,不是本票要预判的范围。 |

**表一结论**:6 个可比对的维度里,5 个严格可吸收(其中 3 个还是推广,覆盖了旧模型表达不了的
形状);第 6 个(动作节奏 vs 数据分辨率)是一个**记录在案但暂不处理**的理论差异,不是被合并
掩盖掉的差异。**→ 模型 A/模型 B 的合并成立。**

### 表二:统一后的 `DecisionMoment` 内部,三种具体形状是否也能合并

架构负责人实读 `nautilus_trader==1.221.0` 的 `Clock` API(本票逐条复核,签名与用途见下)提出了
一个更尖锐的问题:三型里有没有本身就不该被塞进同一个类型层次的。核实结果:

```
Clock.set_timer(name, interval: timedelta, start_time=None, stop_time=None,
                 callback=None, allow_past=True, fire_immediately=False)
Clock.set_time_alert(name, alert_time: datetime, callback=None, override=False, allow_past=True)
```
(签名取自本地安装的 `nautilus_trader.common.component.Clock`,`uv run python -c
"from nautilus_trader.common.component import Clock; help(Clock.set_timer)"` 核实,非转述。)

| 维度 | `SessionMoment` | `PeriodicMoment` | `EventMoment` |
|---|---|---|---|
| 触发机制 | `Clock.set_timer`(或 `set_time_alert` 一次性)| `Clock.set_timer` | 数据订阅回调(`on_quote_tick`/`on_trade_tick`),**不经过 Clock 定时器** |
| `next_utc()` 有意义吗(触发时刻能否在数据到达前算出) | 有意义,纯日历计算 | 有意义,纯日历计算 | **无意义**——触发时刻取决于行情何时到达 |
| 与 Nautilus 原语的关系 | 直接编译成一次 `set_timer` 调用 | 直接编译成一次 `set_timer` 调用,且 `stop_time` 让 session 窗口裁剪**免费**由 Clock 完成 | 编译成「订阅 + 回调」,`Clock` 完全不参与调度 |
| `VectorEngine` 能否原生求值 | 能(bar 字段派生,见 §3 Q2) | 能,但是「按 `every` 重采样」的**近似**,不是「派生」 | **不能**——只能把 `throttle` 当 `PeriodicMoment(every=throttle)` 来近似(见 §3 Q1) |
| `periods_per_year` 能否从声明本身单独算出 | 能(沿用日历) | 能(`every`+日历,表一已推导) | **不能**(tick 到达不规则,`raise`) |
| 是否需要「节流」概念 | 不需要 | 不需要(`every` 本身就是节流) | **需要**(见 §3 Q4) |

**表二结论**:`SessionMoment` 与 `PeriodicMoment` 在每一个维度上都一致——**它们是同一个形状
(定时器型)的两个参数化实例**,`SessionMoment` 甚至可以被理解成
`PeriodicMoment(every=timedelta(days=1), within="session")` 的一个特化(是否真的这样实现留给
实现票判断,本票不强制)。`EventMoment` 在每一个维度上都不同——它是**反应型(handler 形状)**,
不是定时器的一种。**如果把三者塞进一个要求"每个成员都能被同一套代码路径处理"的扁平和类型,
那就是一次错误抽象**——`EventMoment` 会被迫假装有 `next_utc()`,或者调用方要在每处都写
`isinstance` 补丁。

**因此本设计采用两层结构,不是扁平三选一**:

```
DecisionMoment                              # 声明层:一本书"什么时候要重新决策"的完整清单
 ├─ TimerMoment                              # 能预先算出下一次 UTC 触发时刻;编译到 Clock 定时器
 │   ├─ SessionMoment(anchor, inset)         # 现状搬迁,行为不变 —— anchor: OPEN | CLOSE
 │   └─ PeriodicMoment(every, within)        # 新增 —— within: "session" | "24x7"
 └─ EventMoment(on, throttle)                # 触发时刻取决于行情到达;编译到订阅+回调,不经 Clock
```

`DecisionMoment` 仍然是**一个**声明层类型(`BookSpec.moments: tuple[DecisionMoment, ...]`,
`moments_of`/`BOOK_REGISTRY`/`qs-x8s7` 的决策序列比对器都只需要"枚举一本书的时点,不管形状"),
但**实现层("moment 怎么变成一次真实的调度动作")按 `TimerMoment`/`EventMoment` 显式分叉,不
假装统一**。这与本仓已有的模式一致——四个 ABC 缝(`DataSource`/`Factor`/`Strategy`/
`BaseBroker`,`CLAUDE.md`)也是"一个声明式接口,多种实现策略",不是"一种实现套所有场景"。
这就是判据在这里给出的答案:**统一的正确层次是声明,不是实现**——如果连实现都被要求统一,
表二已经证明那会是一次错误抽象。

## 3. moment 编译到 Nautilus 原语,不是新调度器

架构负责人的核心纠正:`SessionMoment`/`PeriodicMoment`/`EventMoment` 不是发明一套新的时间
模型,是给 Nautilus 已有的 `Clock`/订阅原语套一层**声明式外壳**。这个外壳该长什么样,业界有
现成的、结构相同的先例(不是我们自造):

- **QuantConnect LEAN**:`Schedule.On(dateRule, timeRule, callback)`,`DateRules` × `TimeRules`
  正交组合(本票直接 fetch 核实:`Schedule.On(DateRules.EveryDay("SPY"),
  TimeRules.BeforeMarketOpen("SPY", 10), callback)`,
  <https://www.quantconnect.com/docs/v2/writing-algorithms/scheduled-events>)。
- **zipline**:`schedule_function(func, date_rule, time_rule)`,
  `time_rules.market_open(hours=1)`(<https://zipline.ml4trading.io/api-reference.html>,
  未能在线核实——该域名对本环境返回 403——按架构负责人提供的 API 形状转述,与 zipline 广为
  人知的公开 API 一致)。

这与 `SessionMoment(anchor, inset)` / `PeriodicMoment(every, within)` 的分型**同构**——都是
"哪个日历规则 × 哪个时刻规则"的正交组合。**但 Nautilus 本身没有这一层**:它只有 `Clock` 底层
定时器原语(`set_timer`/`set_time_alert`),没有 LEAN/zipline 那种 session-anchored 声明式
抽象。所以本设计不是重复造轮子,是把 LEAN/zipline 已验证过的"日历规则×时刻规则"声明层,补在
Nautilus 缺失的这一层之上——这个区分必须写清楚,否则读者会以为我们又在重复造一个已经存在的
东西。

### 编译目标(每种 moment 变成哪一次 Nautilus 调用)

- **`SessionMoment`** → `clock.set_timer(interval=timedelta(days=1), start_time=moment.next_utc(),
  stop_time=None, callback=...)`。**这已经是今天的代码**——`overnight_etf.py:107-115` 现在就是
  这么写的,只是 `interval=dt.timedelta(days=1)` 是字面量,不是从 moment 读出来的。真实改动量
  是「把字面量换成 `moment.interval` 属性」,`SessionMoment.interval` 恒等于一天——**这比"设计
  一套新模型"小一个量级**,合一之后需要重新估算的是实现票的工作量,不是本设计的复杂度。
- **`PeriodicMoment`** → `clock.set_timer(interval=moment.every, start_time=<session 内=
  session_open+inset,24x7=从当前时刻起对齐 every 边界>, stop_time=<within="session" 时=
  session_close-inset;within="24x7" 时=None>, callback=...)`。**`stop_time` 是 Nautilus 原生
  支持的**(`set_timer` 签名核实见上),这意味着 `within="session"` 的 RTH 窗口裁剪**由 Clock
  免费完成**,执行层完全不需要重新实现一遍 `cadence_session_mask`(`cadence.py:226-256`)那样的
  遮罩逻辑——那份遮罩逻辑继续只服务研究侧(`VectorEngine.session_aware`,pandas 原生,没有
  `Clock` 可用)。
- **`EventMoment`** → `strategy.subscribe_quote_ticks(...)` / `subscribe_trade_ticks(...)`(按
  `on` 选择数据类型)+ 一个应用 `throttle` 的回调,**不经过 `Clock.set_timer`**。`throttle` 的
  **机制**可以直接借用 `nautilus_trader.common.component.Throttler`(本票核实其构造签名:
  `Throttler(name, limit: int, interval: timedelta, clock: Clock, output_send, output_drop=None)`
  ——是一个通用的「消息限速缓冲/丢弃」原语,不像最初以为的那样专属订单/请求限速,`limit=1,
  interval=moment.throttle` 就能表达「每 `throttle` 时间窗最多触发一次」)。但 `throttle` 的
  **策略**(纯时间窗,还是叠加一个价格变化量阈值,还是两者组合)没有先例可抄——Nautilus 的
  `Throttler` 只提供机制,不替我们做"该用哪种节流策略"这个业务判断,最接近的业界参照是行情侧
  的 **conflation / JIT conflation**(报价合并,常见 300ms 一档),但那解决的是"要不要转发这条
  行情",不是"要不要重算目标权重"——这是我们必须自研、自己定验收判据的部分(§3 Q4 的结论不变:
  这是一个待定的闸,不是已解决的问题)。

## 4. 五个必须正面回答的问题

### Q1 — tick 级 moment 对研究闸意味着什么?(要数字,不要判断)

**背景数字**:`docs/adr/0010-*.md` 记录 VectorEngine 5.6ms(20 标的 × 5 折 purged-CV)vs
NautilusEngine 417ms(**1** 标的)= 74x,那个数字是本仓决定「研究闸永远留在 VectorEngine、
永不并入 Nautilus」的直接依据(ADR-0010「明确不做」节)。本票要回答:**这个比值在 tick 尺度上
变成什么**,而不是重复引用那句结论。

**方法**:ADR-0010 的原始测量没有留下可重跑的脚本(不在仓库任何位置——已用
`grep -rn "5.6ms\|417ms\|74x" docs/ research/` 确认),所以本票不复现那次测量,而是用受控合成
数据独立测一遍**同一件事随数据量的变化趋势**——用几何随机游走生成 OHLC,20 个标的、
5/20 均线交叉信号,行数从「日频等价」一路推到「500k 行/标的」(约等于一只活跃美股一天的逐笔
成交量级),分别计时 `VectorEngine.oos_returns`(20 标的一次调用、5 折)和
`NautilusEngine.run`(1 标的一次调用,与 ADR-0010 的测量口径一致——研究闸本就是一次评估全部
标的,执行闸历史上只抽查过 1 个)。

**实测命令**(脚本未提交,临时文件,输出照抄于此,不是"预计"):

```
uv sync --extra dev --extra backtest --extra nautilus   # nautilus-trader==1.221.0
uv run python /tmp/moment_tick_bench.py
```

**实测输出**(CPython 3.11.5,单机,已剔除首次调用的 warm-up 开销):

```
tier                                  VectorEngine(20a,5fold)   NautilusEngine(1a)    ratio
daily-equiv (2.5k bars/asset)              11.08ms              106.30ms           9.6x
minute-equiv 10x (25k bars/asset)          39.59ms              860.44ms          21.7x
second-equiv 40x (100k bars/asset)        138.58ms             3938.12ms          28.4x
tick-equiv 200x (500k bars/asset)         649.90ms            36991.19ms          56.9x
```

(最后一档单独测,`repeats=1`:墙钟 `vector call 1.6s, nautilus call 68.4s`(含一次 warm-up + 一次
计时调用),计时调用本身 36991ms。)

**结论,带数字**:

1. **比值不是常数,是随数据量单调恶化的**——2.5k 行时 9.6x,500k 行时 56.9x,200 倍的行数让
   比值恶化了约 6 倍。绝对时间上,`VectorEngine` 从 200 倍的行数只慢了 59 倍(接近线性),
   `NautilusEngine` 慢了 348 倍(**超线性**——事件循环每根 bar 的 Python 级开销、以及每次
   `.run()` 构造一次完整 `BacktestEngine`/venue/instrument 的固定成本,在数据量变大后完全没有
   被摊薄)。
2. **绝对数字比比值更能说明问题**:500k 行(一只活跃标的一天量级)单次 `NautilusEngine.run()`
   要 **37 秒**。按诚实 `n_trials`=2000 算,`VectorEngine` 在这个数据量下总共 ≈1300 秒
   (≈22 分钟,覆盖全部 20 个标的);`NautilusEngine` 跑同样 2000 次但只覆盖 1 个标的要
   ≈20550 秒(**≈5.7 小时**),覆盖全部 20 个标的要 ≈114 小时。这是 ADR-0010「没人会再跑全量,
   于是诚实的 `n_trials` 失守」在 tick 尺度上的具体数字版本。
3. **诚实的方法论边界**:这次测量把「一行数据」当成 event 数量的代理变量,不区分 bar 更新和
   逐笔成交/报价的消息类型差异——真实 tick 数据的固定开销只会比"500k 根合成 bar"更高。所以上
   表的 `NautilusEngine` 数字是**保守估计(favor Nautilus)**,不是上界。

**Q1 的答案**:tick 原生支持只到**执行/实盘层**(`NautilusEngine` 的 `BacktestEngine` 路径 +
未来的 `TradingNode`),**永不到研究闸**——这是 ADR-0010 既有立场,本票给出它在 tick 尺度上的
具体代价。直接推论:`VectorEngine` **没有** `EventMoment` 的原生求值路径,只能把
`EventMoment(throttle=Δ)` 当 `PeriodicMoment(every=Δ)` 重采样求值——`throttle=None`(逐 tick)
按定义没有向量化近似,研究闸无法定价,因此 `EventMoment.throttle` 设计为**必填**,不允许一本
研究闸测不了的书悄悄进 `BOOK_REGISTRY`(§4 Q4)。

### Q2 — `mark_fields` 派生的向后兼容路径,必须让现有两个 book 的 `moments_of` 输出逐条不变

**推导规则**(只覆盖今天两个注册 book 实际用到的形状,`PeriodicMoment`/`EventMoment` 无
bar 字段可派生——见下方边界):

```
bar_fields_for(moments) 的输入只允许全部由 SessionMoment 组成的元组;
对每个 SessionMoment(anchor, inset):
    anchor is OPEN  -> "open"
    anchor is CLOSE -> "close"
(与今天 contract.py:154-156 的 bar_fields_for 逐字相同,只是入参类型从
 list[DecisionMoment](旧的扁平结构)收窄成 list[SessionMoment])
```

**为什么零迁移成本**:两个注册 book(`overnight_etf`、`us_diversified`,
`src/quant/papertrack/books.py:154-155`)今天全部只用 `SessionAnchor.OPEN`/`CLOSE`,零例外。
把 `DecisionMoment(anchor, field, at, tz)` 这个扁平 dataclass 原样搬进
`SessionMoment(anchor, inset)`(`field`/`at`/`tz` 三个字段留在 `SessionMoment` 上,只是
`inset` 从"由 anchor 反推"变成"随 `SessionMoment` 一起声明",取值对这两本书保持
`OPEN→EXIT_INSET`、`CLOSE→ENTRY_INSET` 不变——迁移时把今天硬编码在 `moments_from_anchors`
里的映射表原样抄成这两本书的显式声明,不改数值),是一次**纯重命名 + 搬字段**的重构,不改一行
运算逻辑。`qs-x8s7` 的决策序列比对器要验证的正是这件事:迁移前后 `moments_of(spec)` 输出的
`(anchor, field, at, tz)` 四元组逐条相同。

**边界(诚实写明,不回避)**:一旦一本 book 声明了 `PeriodicMoment` 或 `EventMoment`(比如
qs-uci7 的分钟档),`bar_fields_for` 对它没有定义——一份「每 15 分钟」的声明不能唯一地对应到
某个 OHLC bar 字段(Q1 已经说明为什么)。`BookSpec.mark_fields` 因此从「总是能算」退化为
「仅当 book 只用 `SessionMoment` 时才有定义」;纯周期/事件书的 `mark_fields` 应为 `None`
(`VectorEngine` 直接拒绝、`NautilusEngine`/`TradingNode` 不需要它)——这是一个诚实的能力收缩,
不是回退到过去两套模型互不知道对方的老问题:`mark_fields` 现在**永远**是 `moments` 的单向
派生(如果能派生的话),不再有独立赋值的路径。

### Q3 — 无 session 市场(crypto 24x7)怎么表达

今天 `moments_from_anchors` 对 `crypto.spot` 直接 `raise ValueError`(`contract.py:112-118`),
因为 `config/markets/crypto_spot.yaml` 只声明 `session: {timezone: UTC}`,没有
`regular_open`/`regular_close`——但它确实声明了 `calendar: 24x7`(`crypto_spot.yaml`,与
`cadence.py:190-201` 的 `daily_periods_per_year`/`trading_minutes_per_year` 已经在读同一个
`calendar` 字段来算年化因子一致)。

`PeriodicMoment(within="24x7")` **不读 `session.regular_open`/`regular_close`**,只读
`calendar` 字段是否等于 `24x7`,`session.timezone`(crypto yaml 已声明)仅用于把 UTC 触发时刻
本地化到日志里,不用于判定是否开市。落地(§3 编译目标已给出):
`set_timer(interval=every, start_time=<从当前时刻对齐到下一个 every 边界>, stop_time=None)`——
不设 `stop_time`,因为 24x7 没有边界要停。`within="session"` 才需要 `stop_time`。`SessionMoment`
(`OPEN`/`CLOSE`)在 crypto 上**继续报错**——这是对的,crypto 真的没有开盘/收盘这两个锚点,
报错不是 bug,是诚实;`PeriodicMoment` 才是 crypto book 该用的形状。

### Q4 — `EventMoment` 的 throttle 语义与成本后果

**语义决定**:`throttle` 是 `EventMoment` 的**必填**字段(不接受 `None` 默认值,与今天
`BookSpec.cadence` 之类"None = 继承默认"的宽松风格刻意不同)。理由直接来自 Q1 的结论——
`throttle=None`(无节流,每 tick 重算)在这个仓库里**不是"更精细的策略",是"研究闸无法定价的
策略"**,让它可以被默默构造出来,就是给一本永远过不了研究闸的 book 留了一条能进
`BOOK_REGISTRY` 的路。逼调用方显式写一个 `timedelta`(哪怕是 `timedelta(0)` 表达"我确实要
逐 tick",但这必须是一次看得见的选择)与本仓一贯的 fail-closed 风格一致(`live-arming`、
`cost_profile` 硬约束)。

**机制可以借,策略不能借(§3 已给出核实过的细节)**:`throttle` 的底层限速机制可以直接复用
`nautilus_trader.common.component.Throttler(limit=1, interval=throttle)`(通用消息限速原语,
非订单/请求专属——本票核实签名后修正了这一点),但"选纯时间窗还是叠加变化量阈值"没有先例可
抄(Nautilus 的 `Throttler` 不替我们做这个业务判断;最接近的业界参照——行情侧的 conflation——
解决的是"要不要转发",不是"要不要重算权重")。

**成本后果(本票不解决,但写明这是一个待定的闸)**:`throttle` 越小,决策频率越高,
`run_experiment`/`book_e2e` 计的换手(`VectorEngine.oos_returns` 里 `dw =
w_test.diff()...cost = model.cost(dw, win)`,`engine.py:118-125`)就越可能被低估——今天的
`cost_profile`(CONTEXT.md:us/cn 三档单边 bps)是按**日频**换手校准的实测值,`qs-uci7` 自己的
取证已经写明"日频的 cost_profile 用在分钟上会严重低估"。`EventMoment` 比分钟档还细一级,这个
低估只会更严重。**本票明确把这标成一个未建的闸**:在 `qs-uci7`(分钟档成本模型)验证通过之前,
任何 `EventMoment` 书哪怕通过了"用 throttle 重采样后可被 VectorEngine 定价"这道门,也不该被
认为过了研究闸——它过的是一个用日频成本模型冒充分钟/tick 成本模型的假研究闸。

### Q5 — `overnight_etf.py:44` 的 `next_fire_utc` 与 `:41` 的 `_EXCHANGE_TZ`,两处重复如何消失

**核实(本票新查证)**:这两个定义**今天已经是死代码**——`grep -rn "next_fire_utc" src/
tests/` 命中的唯一一处就是它自己的定义(`overnight_etf.py:44`),没有任何调用方;
`build_strategy_class()` 里真正被 live 节点用来挂表的是 `moment.next_utc()`
(`overnight_etf.py:108`,来自 `self.config.moments`——即 `TradableToken.moments`,
`contract.py:220` 铸造),不是模块自己的 `next_fire_utc`。逐行比对,两份实现算法完全相同
(都是 `now.replace(hour=at.hour, minute=at.minute, ...)`,过了就 `+= timedelta(days=1)`),
区别只在于 `_EXCHANGE_TZ`(`overnight_etf.py:41`,硬编码 `America/New_York`)而
`DecisionMoment.tz` 来自市场 yaml 的 `session.timezone`(`contract.py:119`,对 `us.stock`
恰好也是 `America/New_York`,两处巧合地不冲突,但一处是真源、一处是抄本)。

**消失方式**:不需要"迁移",因为没有调用方需要迁移——**直接删除** `overnight_etf.py:41`
(`_EXCHANGE_TZ`)与 `:44-53`(`next_fire_utc`)。这是本票交给实现票(`qs-ohjv`/后续实现票)的
一条具体、零风险的清理项:删除前跑一次 `grep -rn "next_fire_utc\|_EXCHANGE_TZ" src/ tests/`
确认调用方仍是零,删除后 `ruff`/`mypy`/`pytest tests/strategy` 应该全绿且没有一行断言变化。
合一之后的规则:任何 live 策略都不该拥有自己的时钟常量或时钟算法——`_EXCHANGE_TZ` 这一类
"策略自己以为知道市场几点开盘"的写法,正是 `contract.py` 模块 docstring 开篇要防的那种分叉。

## 5. Nautilus bar 时间戳语义:必须显式对齐的两个开关(架构负责人补充,本票核实后收窄结论)

**核实结果与架构负责人的原始表述有一处需要收窄的地方**:Nautilus 确实有两个相关开关
(`nautilus_trader.data.config.DataEngineConfig`,本地源码核实,`data/config.py:28-34,62-63`):

```
time_bars_interval_type: str = "left-open"          # (start, end] —— 开区间起点,闭区间终点
time_bars_timestamp_on_close: bool = True           # bar 的 ts_event 打在收盘时刻,不是开盘
```

**但这两个开关只管 Nautilus 自己内部的 bar 聚合器**(从 tick/quote 流现算 bar 时生效)。今天
`NautilusEngine.run()` 走的是**外部灌入 bar** 的路径(`_nautilus_fills`,
`nautilus_engine.py:142-274`):`BarDataWrangler(bar_type=..., instrument=...).process(df)`
(`:274`)把我们自己的 `ts` 列**原样**当成 Nautilus `Bar` 的 `ts_event`,`ts_init = ts_event +
ts_init_delta`(默认 `ts_init_delta=0`,`:274` 未传该参数——本票核实
`BarDataWrangler.process` 的文档字符串:"Expects columns ['open','high','low','close','volume']
with 'timestamp' index"),**不做任何开闭区间/收盘判定的转换**。也就是说:

1. **今天的 `SessionMoment` 触发时刻(`moments_from_anchors`)完全不读任何 bar 的 `ts`**——它
   由 `market_config(market)["session"]["regular_open"/"regular_close"]` + `dt.date.today()`
   直接构造墙钟时刻(`contract.py:120-122`),所以「区间开闭 / timestamp-on-close」这两个开关
   对现状**完全不适用**,不存在需要现在对齐的分歧。
2. **这两个开关只在未来一种具体场景下才变得 load-bearing**:如果 `PeriodicMoment`/
   `EventMoment` 的实现票选择让 **Nautilus 自己的聚合器**从 tick/quote 现算 bar(而不是像
   今天这样由我们灌入现成的 bar),那时 `time_bars_interval_type`/`time_bars_timestamp_on_close`
   必须显式钉死成与我们自己 `raw→bars` 管线的 `ts` 约定一致的值,不能留在 Nautilus 的默认值上
   "顺便对上"。**本票在此明确写下一条实现票必须补的断言测试**:给定一根 bar 的收盘时刻,
   由它派生出的 `moment_utc` 必须等于该收盘时刻,不能悄悄等于开盘时刻——这条测试目前不存在,
   属于 `PeriodicMoment`/`EventMoment` 落地时的验收项,不是本票范围。
3. **一个诚实的、独立于本设计的既有缺口**:`src/quant/data/base.py:19` 只写「Returned
   DataFrames always have columns: [ts, open, high, low, close, volume] with tz-aware UTC
   timestamps, sorted ascending」——**没有一处明文说 `ts` 代表 bar 的开盘还是收盘时刻**(日线
   场景下 `ts` 通常被当成"交易日期"标签,天然含糊)。这个含糊今天不构成 bug,因为
   `SessionMoment` 从不读它(见上第 1 点);但它是`PeriodicMoment`/`EventMoment` 一旦需要
   `time_bars_timestamp_on_close` 对齐时,**第一个要澄清的既有事实**,建议后续实现票或独立的
   文档票把它显式写进 `DataSource.fetch_bars` 的 docstring,而不是继续含糊。

## 6. `ts_event` vs `ts_init`:`DecisionMoment` 的触发时刻该对齐哪一个

Nautilus 区分 `ts_event`(数据在交易所/数据源侧真实发生的时刻)与 `ts_init`(对象在 Nautilus
内部被认定可用的时刻);排序与防前视依据的是 `ts_init` 的稳定排序,不是 `ts_event`——这是
Nautilus 用来处理"行情因网络抖动而乱序到达"的机制,`ts_event` 可能比 `ts_init` 早到、但处理
顺序永远按 `ts_init` 走。

**这对 `DecisionMoment` 意味着什么,分两种情况说清楚**:

- **`TimerMoment`(`SessionMoment`/`PeriodicMoment`)**:触发时刻本来就是由 `Clock` 按墙钟算出来
  的("现在几点了"这件事本身在回测里就是按处理顺序推进的),不存在"这个时刻是 `ts_event` 还是
  `ts_init`"的歧义——`Clock` 只有一个时间轴。
- **`EventMoment`**:触发时刻是"这条行情被策略的回调处理到"的那一刻,也就是它在
  `ts_init` 排序下被派发给策略的时刻。`qs-x8s7` 的 `Decision.moment_utc`(决策序列 replay 工具)
  记录这个触发时刻时,**必须记 `ts_init`(或等价地——策略回调被调用时 `Clock` 报告的当前时刻),
  不能记 `ts_event`**——否则同一段行情在"真实网络乱序到达"的 shadow 环境与"整整齐齐重放"的
  离线环境里,会因为 `ts_event`/`ts_init` 的差值不同而算出不一样的决策序列,而这差异跟策略本身
  有没有变毫无关系,纯粹是记录口径选错了字段。这一条要求写进 `qs-x8s7` 的实现,不是本票范围,
  但必须现在写下来,否则那张票会记错字段而不自知。

**是否已经隐含做对了**:今天 `run_track`/`_replay`(`track.py:150`,`for asof in dates:`)的
`asof` 直接取自我们自己 pandas 面板的 `ts` 索引值,不经过 Nautilus 对象——所以这条对齐要求今天
**不适用**(现状是纯 pandas 路径,没有 `ts_event`/`ts_init` 的区分可言),它只在
`EventMoment`/`PeriodicMoment` 真正接到 Nautilus 的 tick 流时才需要被落实。

## 7. as-of / 知晓时刻:一个刻意划出范围的维度

`DecisionMoment` 只回答「这本书什么时候要做决策」,不回答「这次决策看到的数据切片,是以哪个
知晓时刻(transaction time,业界的 bitemporal 术语)冻结的」——这是本仓「PIT 严格无前视」这条
红线的具体承载点(`CLAUDE.md`)。

**本设计明确表态:这个维度不纳入 `DecisionMoment`,是刻意的范围外决定,不是遗漏。** 理由是
它在这个仓库里已经有一个正交、显式、被强制检查的家:`BookSpec.target_weights` 的类型是
`WeightFn = Callable[[Mapping[str, pd.DataFrame], pd.Timestamp, str], ...]`
(`papertrack/spec.py:24-26`,注释原文:"Causal weight callback: (field-panels, asof, mark
field) -> ..."),`asof` 参数就是知晓时刻的冻结点,且 `assert_causal`(生命周期契约 spec 已提到
"已落地")强制它不能读到 `asof` 之后的数据。今天 `run_track`/`_replay` 里
`asof` 直接等于触发这次决策的那根 bar 的 `ts`(`track.py:150`,`for asof in dates:` 循环体里
`spec.target_weights(panel, asof, field)`)——也就是说,在当前的实现里,「决策发生的时刻」与
「数据冻结的知晓时刻」**恰好重合**,但它们是两个不同的概念,只是今天共享同一个值。把
`DecisionMoment` 和 `asof` 强行合并成一个字段,会重新制造一次"两个不同问题被同一个变量回答"
的耦合——这正是本票开篇要拆掉的那类问题的翻版。**结论:`DecisionMoment` 管 WHEN,
`WeightFn` 的 `asof` 参数管 WHAT 数据可见,两者正交、各自归位,不重复建模。**

## 8. 坏消息:Nautilus 不是流处理系统,没有 watermark(明确写进风险,不回避)

Nautilus 没有 watermark 概念,不提供 Flink 那种"允许迟到 / side output"机制——它靠 `ts_init`
稳定排序保证处理顺序,不代表它能处理"这条数据虽然按 `ts_init` 排在前面,但其实是别的数据源
迟到补发的"这类情形。如果 `EventMoment`/未来的实时 feed 需要处理迟到数据(`quant.data.feed`
纪律层,`docs/architecture/live-and-event-driven.md` §5.1),那一层要**自己做**,借不到 Nautilus
的能力。本票不解决这个问题,但明确记在这里,不让它被"我们已经在用 Nautilus 了"这句话悄悄
掩盖。

## 9. 顺带发现(§1 第四条证据的完整记录,供实现票参考,非本票交付)

`moments_from_anchors`(`contract.py:126-129`)把 `SessionAnchor.OPEN → EXIT_INSET`、
`SessionAnchor.CLOSE → ENTRY_INSET` 焊死在共享构造器里,这个映射其实描述的是
`overnight_etf_book` 一本书的方向假设(收盘买入=入场、开盘卖出=离场),不是市场或锚点本身的
性质。今天两个注册 book 不会暴露这个洞(`us_diversified` 只用 `CLOSE`;`overnight_etf` 恰好
符合这个方向)。`SessionMoment(anchor, inset)` 里 `inset` 变成书自己声明的字段(而不是从
`anchor` 反推)已经在设计形状里修好了这个问题(§2 表二)——**实现票(`qs-ohjv`)迁移
`overnight_etf_book` 时应当把 `inset=EXIT_INSET` 显式写在它的 `SessionMoment(OPEN, ...)`
声明上、`inset=ENTRY_INSET` 写在 `SessionMoment(CLOSE, ...)` 声明上,而不是继续依赖一个通用
函数里的隐藏映射表**。这修复对现有两本书的 `moments_of` 输出是逐条不变的(数值没变,只是
来源从"隐式表"变成"显式字段")——`qs-x8s7` 比对器应该照常通过。

## 10. 不做(本票明确划界)

- **不实现代码。** 本票交付 ADR-0011 + 本 spec + `CONTEXT.md` 术语;`SessionMoment` /
  `PeriodicMoment` / `EventMoment` / `BookSpec.moments` 一等字段的落地是 `qs-ohjv`(迁移注册
  book)与后续实现票的范围。
- **不解决分钟/tick 成本模型。** 那是 `qs-uci7`(已声明"成本模型先于时点扩展"),本票只在 §4
  Q4 写明它是 `EventMoment` 落地前必须先过的闸。
- **不给 `EventMoment` 在 `NautilusEngine`/`TradingNode` 上的接线细节**(`subscribe_quote_ticks`
  的回调怎么应用 `Throttler`、节流状态存哪)——那是把这份设计变成代码时的实现票范围,本票只
  钉死语义(`throttle` 必填、机制可借 `Throttler`、无节流书不可注册)。
- **不新增第三种"半 tick"引擎**——呼应 ADR-0010「不引第三个引擎」:`EventMoment` 走
  `NautilusEngine`/`TradingNode`,不会催生一个介于 `VectorEngine`/`NautilusEngine` 之间的新
  执行路径。
- **不解决迟到数据 / watermark 语义。** §8 已写明这是 Nautilus 借不到的能力,需要独立方案,
  不在本票范围。
- **不解决"数据分辨率"与"动作节奏"的正交拆分。** §2 表一已记录这是一个理论差异,但零个真实
  book 触碰它,按三次法则暂不预先建模。

## 参考

- `docs/adr/0010-nautilus-as-hard-dependency-retire-parallel-abstractions.md`
- `docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md` §1/§4
- `src/quant/strategy/contract.py`、`src/quant/core/cadence.py`、
  `src/quant/papertrack/spec.py`、`src/quant/strategy/overnight_etf.py`、
  `src/quant/papertrack/track.py`、`tests/strategy/test_moment_primitive.py`
- Sandi Metz,《The Wrong Abstraction》(RailsConf 2014),
  <https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction>
- False Abstraction Antipattern,<https://mortoray.com/the-false-abstraction-antipattern/>
- QuantConnect LEAN `Schedule.On`/`DateRules`/`TimeRules`,
  <https://www.quantconnect.com/docs/v2/writing-algorithms/scheduled-events>(本票 fetch 核实)
- zipline `schedule_function`/`date_rules`/`time_rules`,
  <https://zipline.ml4trading.io/api-reference.html>(未能在线核实,按广为人知的公开 API 转述)
- `nautilus_trader==1.221.0`:`common.component.Clock.set_timer`/`set_time_alert`/`Throttler`、
  `data.config.DataEngineConfig`、`persistence.wranglers.BarDataWrangler`(均本地源码/`help()`
  核实,非转述)
- qs-x8s7(决策序列 replay + 比对器,本票依赖它验证 Q2 的向后兼容承诺,以及 §6 的 `ts_init`
  记录口径)、qs-ohjv(迁移注册 book)、qs-uci7(分钟档接线 + 成本模型)
