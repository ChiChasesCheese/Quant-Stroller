# 6 · 设计模式与抽象工艺

> 一句话定位:换代码轮追问的分——"你怎么组织一个六万行的系统"。

!!! abstract "本章 20%(读完这个盒子拿到 80%)"
    - **模式的价值不是复用代码,是限定变化的方向。** 一个抽象只有在"未来会有第二个实现"**且**"上层不该知道差异"时才值得付它的钱。两条缺一条就是过度设计。
    - **"加一个实现要动几行"是扩展点设计好坏的可证伪指标。** 本仓加一个数据源 = 一个子类 + 工厂表一行 + yaml 一行,零处修改上层。答不出这个数字的人,他的"分层架构"多半只是画在文档里。
    - **四个 ABC 缝撑起 66,322 行**:`DataSource` / `Factor` / `Strategy` / `BaseBroker`。缝的位置比缝的数量重要——它们分别切在**vendor 差异**、**信号计算**、**下单决策**、**venue 差异**这四条独立的变化轴上。
    - **Protocol 与 ABC 是两种子类型,不是两种风格**:结构化 vs 名义。需要共享默认实现 → ABC;要给外部类型/已有类型加契约 → Protocol。本仓两者都用,能说清判据比背名字值钱。
    - **Template Method 的真正用途是钉不变量**,不是省代码:`BaseBroker.market_buy` 把 `client_id` 做成必填参数(`src/quant/broker/base.py:79`),于是"忘了传幂等键"从运行期事故变成写不出来的代码。
    - **适配器有时还要保住领域不变量**:`strategy_signal_fn` 每次调用都在**截断后的 bars** 上重算(`src/quant/strategy/adapter.py:56`),否则接口是通的、因果性是断的——这是接口翻译里最容易漏的一类 bug。
    - **让非法状态不可表示** > 运行期校验 > 文档 > 靠人记。本仓把"伪造一个 PASS"从校验问题变成**不可构造**问题(`src/quant/experiment/_battery_seal.py:17`),再用 import-linter 的 `protected` 契约在架构层锁死谁能碰它(`.importlinter:93`)。
    - **深模块 = 窄接口 + 厚实现**。判断一个抽象好不好,看"接口复杂度 ÷ 它省掉的复杂度",不看它有多通用。
    - **不要加抽象的三种情况**:只有一个实现、变化方向未知、抽象比重复更难改。三次法则要打补丁:**第三次重复要看的是"三次是否沿同一条轴变化"**,不是数到三就抽。

---

## 一个核心命题:抽象限定变化的方向

面试里被问"你怎么设计抽象",90% 的人答"为了复用"。这是错的量级问题——复用只是副产品。抽象真正做的事是:**把可能发生的变化,压缩到一个你指定的方向上**。

`DataSource` 这条缝的存在,不是为了少写代码(每个 vendor 的实现互不相同,一行都复用不了),而是为了让"换 vendor"这件事**只能**从一个地方发生:实现 `fetch_bars`。上层的因子、策略、回测引擎不可能因为换了数据商而需要修改——不是因为它们写得好,而是因为它们**够不着** vendor 这个概念。

### 值不值得抽的两条判据

| 判据 | 通过的样子 | 不通过就会怎样 |
| --- | --- | --- |
| ① 未来会有第二个实现 | 已经有两个,或明确知道第二个在路上(如"下个月接 CN 数据") | 抽象成了单实现的空壳,每次改动要改两层 |
| ② 上层不该知道差异 | 上层代码里出现 `isinstance` / `if vendor == …` 就是判据②失败 | 抽象泄漏:接口在,但调用方仍在按实现分支 |

**两条必须同时成立**。只满足①的典型反例:两个实现差异巨大且上层**必须**知道差异(比如"研究引擎"和"执行引擎"——本仓刻意**不**让它们共享一个抽象基类,而是各自实现 `BacktestEngine` Protocol 的同一个方法 `oos_returns`,由 `engine_for(mode)` 在**调用点**显式选择,`src/quant/backtest/__init__.py:25`)。

**面试话术**:「我判断一个抽象值不值得,问两个问题:第二个实现在哪?上层需不需要知道它们的差别?第二个问题答'需要',那我就不做抽象,做一个显式的选择点。」

---

## 主线:四个 ABC 缝

这张图回答:一次交易决策要穿过哪四道可替换的缝,以及每道缝把什么变化关在了外面。

```mermaid
flowchart LR
    V["vendor 与交易所 API"] --> A["缝一 DataSource<br/>fetch_bars 13 个实现"]
    A --> B["bars 规范复权序列"]
    B --> C["缝二 Factor<br/>compute 7 个实现"]
    C --> D["缝三 Strategy<br/>signals 4 个 + PortfolioStrategy 9 个"]
    D --> E["引擎 VectorEngine 研究闸<br/>NautilusEngine 执行闸"]
    E --> F["缝四 BaseBroker<br/>submit 4 个实现"]
    F --> G["venue paper 或 sandbox 或 live"]
```

四条缝分别把这四类变化关在外面:**vendor 格式与分页**、**指标算法**、**下单逻辑**、**venue 协议与精度规则**。它们互不相交,这才是"四条"而不是"一条通用插件接口"的理由。

### 缝一 · `DataSource`(`src/quant/data/base.py:49`)

| 面 | 内容 | 为什么是它 |
| --- | --- | --- |
| 抽象方法 | `fetch_bars(symbol, timeframe, start, end)`(`src/quant/data/base.py:129`) | 返回 `[ts,ohlcv]` UTC 升序去重——**这是整个数据面唯一的汇合点** |
| 带默认的方法 | `supports(symbol)` 默认 `True`(`src/quant/data/base.py:125`) | 多数源支持全部标的;只有分市场的源才需要覆写 |
| 可选面 | `async stream_bars`(`src/quant/data/base.py:139`) | **全仓唯一的 async 面**——async 只在真正有流的地方出现,不污染其余 |

**契约的关键在返回值,不在签名**:UTC、升序、去重、列序固定。这四条不是文档约定,是被 adapter 契约测试钉住的——乱序加重复的 vendor 行必须归一成同一份 bars。签名谁都能对上,**返回值形状对不上的适配器是最难查的一类 bug**,因为它在几层之上才炸。

### 缝二 · `Factor`(`src/quant/alpha/base.py:10`)

唯一抽象方法 `compute(bars) -> pd.Series`(`src/quant/alpha/base.py:14`),`__call__` 是 Template Method(`src/quant/alpha/base.py:18`)。一个因子只被允许做一件事:从 bars 生出一列。

**面试点**:为什么抽象方法只有一个?因为"因子"这个概念本身只有一个自由度。**抽象方法的数量应该等于领域概念的自由度**;多出来的每一个都是在强迫未来的实现者回答一个他不关心的问题。

### 缝三 · `Strategy`(`src/quant/strategy/base.py:22`)

抽象 `signals(bars) -> Signal`(`src/quant/strategy/base.py:26`),外加一对可选的事件面:`on_bar(bar)`(`src/quant/strategy/base.py:33`)与 `supports_events()`(`src/quant/strategy/base.py:48`)。

这是**双模式接口**的典型:向量模式(一次算完整段)与事件模式(逐 bar 推进)。设计要点是**用一个布尔查询而不是两个基类**来表达可选能力——两个基类会逼上层做 `isinstance` 分支,而 `supports_events()` 让上层写成一个 if,并且默认值让 9 成实现不必关心。

### 缝四 · `BaseBroker`(`src/quant/broker/base.py:15`)

| 类别 | 方法 |
| --- | --- |
| 抽象(必须实现) | `submit`(`src/quant/broker/base.py:23`)、`cancel`、`positions`、`account` |
| 带默认实现 | `supports` / `modify`(`src/quant/broker/base.py:29`)/ `acknowledge`(`:39`)/ `margin_used`(`:49`)/ `open_orders`(`:61`)/ `market_buy`(`:79`)/ `market_sell`(`:92`) |

**抽象四个、默认七个**,这个比例本身是设计决策:一个新 venue 的适配器作者只需要回答"怎么发单、怎么撤、持仓在哪、账户在哪"四个问题,其余七个要么有合理默认(不支持保证金的现货 venue,`margin_used` 返回 0),要么是用四个原语拼出来的便利方法。

### 可证伪指标:加一个实现要动几行

| 缝 | 加一个实现要改什么 | 上层改动 |
| --- | --- | --- |
| `DataSource` | 一个子类实现 `fetch_bars` + `_SOURCE_BUILDERS` 一行(`src/quant/data/ingest.py:35`)+ market yaml 里 `data.source` 一行 | **0** |
| `Factor` | 一个子类实现 `compute` | **0** |
| `Strategy` | 一个子类实现 `signals` | **0** |
| `BaseBroker` | 一个子类实现四个抽象方法 + `resolve_brokers` 路由表一行(`src/quant/execution/broker_factory.py:78`) | **0** |

**这是面试里最有杀伤力的一句**:「我们的扩展点好不好,可以量化——加一个数据源要动三处、共三行,且上层零改动。如果这个数字是'要改七个文件',那说明缝切错了位置。」

反过来说,**这个指标也会诚实地暴露缺陷**:注册表需要一行、yaml 需要一行,说明这条缝还没有完全做到"只写子类",它依赖一次显式登记。这是刻意的取舍——用自动发现(扫描包、装饰器注册)可以把它降到零,代价是**启动时的导入副作用**和"哪个实现被选中"变得不可静态推断。在一个要求配置可复现的研究系统里,显式登记赢。

---

## Protocol vs ABC:两种子类型

| 维度 | ABC(名义子类型) | Protocol(结构化子类型) |
| --- | --- | --- |
| 关系怎么建立 | 必须显式继承 | 方法签名对上就算实现,**不需要 import** |
| 能否共享默认实现 | 能(Template Method 的载体) | 不能(除非写默认方法体,但那会诱导继承) |
| 能否给外部/已有类型加契约 | 不能(改不了别人的基类) | **能** |
| 运行时 `isinstance` | 天然支持 | 需要 `@runtime_checkable`,且只查方法名不查签名 |
| 抽象方法漏实现何时报错 | 实例化时立刻 `TypeError` | 只有 mypy 报;运行期到调用才炸 |

### 本仓的三个实例

| 类型 | 形态 | 为什么选它 |
| --- | --- | --- |
| `DataSource` | **ABC**(`src/quant/data/base.py:49`) | 有默认实现要共享(`supports` 默认 True),且实现者全在仓内——名义继承带来的"实例化即报错"是净收益 |
| `BarStore` | **纯 Protocol**(`src/quant/data/storage/base.py:22`) | 存储后端是"可替换的外围"(DuckDB、CSV、intraday parquet),Protocol 让实现无需 import 契约,测试里一个几十行的假 store 就能顶上 |
| `BacktestEngine` | **Protocol**(`src/quant/backtest/engine.py:28`) | 两个引擎(`VectorEngine`、`NautilusEngine`)一个在核心一个在 optional extra;Protocol 让**懒导入**成立——`engine_for("e2e")` 才 import Nautilus,核心安装不必付这笔依赖的钱 |

这张图回答:面对一个新的可替换点,该做 ABC 还是 Protocol。

```mermaid
flowchart TD
    S["要给一个可替换点定契约"] --> Q1{"有默认实现要共享吗"}
    Q1 -->|有| ABC["选 ABC<br/>默认实现即 Template Method"]
    Q1 -->|没有| Q2{"实现者是外部类型<br/>或已有的第三方类吗"}
    Q2 -->|是| PROTO["选 Protocol<br/>结构对上即可"]
    Q2 -->|否| Q3{"需要运行时 isinstance 分支吗"}
    Q3 -->|需要| ABC2["ABC 或 runtime_checkable Protocol"]
    Q3 -->|不需要| PROTO2["选 Protocol<br/>更少耦合,测试替身更轻"]
```

**一句可复述的判据**:「有默认实现选 ABC,没有就选 Protocol;Protocol 的真正好处不是少写一个 import,是**实现方不必依赖契约方**,依赖箭头因此可以只指向一个方向。」

---

## 模式逐个过

格式:**意图 → 本仓落点 → 面试怎么被问 → 什么时候是过度设计**。

### Adapter(接口翻译)

**意图**:把 A 接口的对象包成 B 接口。

**落点一(仓内两种策略接口 → 统一 `SignalFn`)**:`strategy_signal_fn` / `portfolio_signal_fn`(`src/quant/strategy/adapter.py:56`)。单资产 `Strategy` 发的是事件、组合 `PortfolioStrategy` 发的是权重面板,回测引擎只认一种 `SignalFn`。

**这是本章最值得讲的一个例子**,因为它展示了适配器的一个高级职责:**翻译接口的同时保住领域不变量**。

```python
def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    index = bundle["close"].index
    cutoff = index.max()
    truncated = bars[bars["ts"] <= cutoff]      # ← 关键:按 bundle 的最后一天截断
    pos = position_from_signal(strategy.signals(truncated))
    pos.index = pd.Index(truncated["ts"].to_numpy())
    return pos.to_frame(name=code).reindex(index).fillna(0.0)
```

朴素写法是"算一次信号缓存起来,每次调用切片返回"——接口完全等价,**而且更快**。但那样写会让**截断不变性闸**(前视检测,`src/quant/experiment/gates.py:28`)永远通过:闸的做法是拿掉未来的 bars 再调一次,看共享日期上的信号是否逐点相同。缓存版本无论策略是否偷看未来,切片都相同,于是**闸失效但没有任何报错**。

每次在截断历史上重算,才让"因果的策略过闸、偷看未来的策略挂闸"成立。**代价是重复计算**,这是明确的取舍:用 CPU 换一个可测的正确性属性。

**面试怎么被问**:「适配器不就是转一下参数吗?」——答:「大部分时候是。但当被适配的两侧对**调用时机**的语义假设不同时,适配器就得承担不变量。我们这个例子里,朴素缓存会让一个前视检测闸静默失效。」

**落点二(仓内 → 外部框架)**:`NautilusEngine`(`src/quant/backtest/nautilus_engine.py:59`)把本仓 `Strategy` 包成 Nautilus 的 replay 策略,策略本身一行不改;`signal_source="incremental"`(`src/quant/backtest/nautilus_engine.py:71`)复刻 live 的截断语义,让 e2e 闸测的是真实执行路径而不是一个更方便的近似。

**什么时候是过度设计**:只有一个被适配对象、且你控制两侧代码时——直接改签名。

### Registry(注册表)

**意图**:运行期按 key 找实现,把"谁被选中"从编译期推到配置期。

**落点**:`quant.data.registry`(`src/quant/data/registry.py:12`),key 是 `(market_full, mode)`,四个动词 `register` / `source_for` / `is_registered` / `clear`。注意 `clear()` 的存在——**注册表必须可清空,否则测试之间会串味**。

**一个跨进程的坑值得单独讲**:`_LIBRARY_REGISTRY`(`src/quant/alpha/library.py:338`)在 loky 子进程里是空的,因为**子进程不继承父进程的模块全局**,必须由父进程把 specs 作为参数传进去、在 child 里 `set_library_registry` 重新播种(`src/quant/experiment/alpha_queue.py:229`)。

**面试怎么被问**:「全局注册表不是全局可变状态吗?」——答:「是,所以它要满足三条:可清空、注册幂等且非覆盖(重复注册不静默替换)、并且**在多进程下有明确的播种协议**。第三条是最常被漏掉的,它会表现成'本地跑对、并行跑错'。」

**什么时候是过度设计**:实现集合在编译期已知且不会变时,一个 dict 常量就够,不必要 register 动词。

### Factory(工厂)

三处形态,刚好覆盖三种典型:

| 形态 | 落点 | 特征 |
| --- | --- | --- |
| **表驱动工厂** | `_SOURCE_BUILDERS: dict[str, Callable[[dict], DataSource]]`(`src/quant/data/ingest.py:35`) | 一行一个 vendor,配置里的字符串直接是 key;未知 key 报错并列出已知集合 |
| **策略路由工厂** | `resolve_brokers(market, mode)`(`src/quant/execution/broker_factory.py:78`) | 把 `venue_mode`(`paper`/`sandbox`/`live`)解析成具体 broker;**缺 key 或 endpoint 与 mode 矛盾一律硬拒**(`LiveBrokerConfigError`,`src/quant/execution/broker_factory.py:68`),绝不静默连真实 venue |
| **角色工厂** | `engine_for(mode)`(`src/quant/backtest/__init__.py:25`) | 不是按类型选,是按**用途**选:`"research"` 要便宜(跑几千次),`"e2e"` 要真实(只跑过闸的);optional extra 懒导入 |

**面试怎么被问**:「工厂和直接 new 有什么区别?」——答:「工厂值钱的地方不是造对象,是**把'不该发生的组合'挡在构造之前**。我们的 broker 工厂在构造真实 broker **之前**校验 live-arming,所以'配错了连上真钱'这件事在类型层面就不可达。」

**什么时候是过度设计**:实现只有一个,或者选择逻辑就是 `if`——写 `if` 更好读。

### Template Method

**意图**:基类固定骨架,子类填空。

**落点一**:`Factor.__call__`(`src/quant/alpha/base.py:18`)包住子类的 `compute`。

**落点二(更值钱)**:`BaseBroker.market_buy(symbol, qty, client_id)`(`src/quant/broker/base.py:79`)。它是用抽象的 `submit` 拼出来的便利方法,但真正的价值在签名:`client_id` 是**必填位置参数**。于是"下一个没有幂等键的市价单"这件事,**写不出来**。

这就是 Template Method 的第二种用途:不是省代码,是**把不变量钉在唯一的入口上**。基类替所有子类回答了"幂等键从哪来"这个问题,子类没有机会答错。

**什么时候是过度设计**:骨架只有一步、或子类需要改变步骤顺序时——那说明你要的是组合(把步骤做成参数)而不是继承。

### Strategy 模式(把算法做成对象)

| 落点 | Protocol | 实现 |
| --- | --- | --- |
| 成本模型 | `CostModel`(`src/quant/backtest/costs.py`) | `FlatCost` / `PanelCost` / `ExecutionStyleCost` + 工厂 `profile_cost` / `realistic_cost_bps`(qs-6yyk.10 把 `ProfileCost`/`RealisticCost` 折叠进工厂,`ExecutionStyleCost` 保留——真能力非重复) |
| 交易保护 | `Protection`(`src/quant/execution/protections.py:63`) | `CooldownPeriod`(`:70`)/ `StoplossGuard`(`:84`)/ `MaxDrawdownStop`(`:111`) |

**这里有个反直觉的观察**:成本模型不是因为"想支持多种成本"才有多个实现,而是因为**成本假设是研究结论的一部分**。把它做成可替换对象,等价于强迫每个回测显式声明"我用的是哪一档成本"。抽象在这里承担的是**审计**职责,不是灵活性职责。

**面试怎么被问**:「策略模式和多态有什么区别?」——答:「没有语言层面的区别,区别在意图:多态是同一族对象的自然行为差异,策略模式是**把一个决策显式外置成参数**,好让调用方为它负责。」

### Null Object

**意图**:用一个"什么都不做但接口完整"的实现,消灭 `if x is not None`。

**落点**:`NullTrackingSink`(`src/quant/experiment/tracking.py:30`)、`NullDecaySink`(`src/quant/experiment/decay_monitor.py:291`);接线处一律写成 `sink or NullDecaySink()`。工厂遇到未知 backend 时**warn 后退回 Null**(`src/quant/experiment/tracking.py`),而不是抛错——因为 tracking 是旁路,它挂了不该拖垮判决。

**这里有一条重要的边界**:Null Object **只适用于旁路**。同样的"未知配置退回默认"如果发生在 broker 工厂里就是灾难——所以那里是硬拒(`LiveBrokerConfigError`)。

**面试话术**:「Null Object 的适用条件是'缺失是合法状态'。判决链上的缺失不是合法状态,那里要 fail-closed。同一个模式在两个位置一个正确一个致命,取决于**这条路径上错误的代价是否对称**。」

**什么时候是过度设计**:只有一个可选依赖且只在一处判空时——`if` 更直白。

### Decorator / 函数组合

**意图**:同形状的变换可以任意叠加。

**落点**:`TopOverlay.__call__` 是一个 `ConstructFn`,签名 `(weights, bundle) -> weights`(`src/quant/strategy/top_overlay.py:25`),与 `MacroRegimeOverlay` 同形状。

这张图回答:为什么"同形状"这三个字是全部的设计内容。

```mermaid
flowchart LR
    W0["book 原始权重"] --> O1["overlay A<br/>weights bundle 到 weights"]
    O1 --> O2["overlay B<br/>同一形状"]
    O2 --> O3["overlay C<br/>同一形状"]
    O3 --> W1["最终权重"]
    W0 -.->|"任意子集 任意顺序"| W1
```

**关键取舍**:同形状带来自由组合,代价是**顺序变得有语义但类型不表达它**——先做 vol-target 再做 top-N,和反过来,结果不同。本仓的处理是把顺序写进 book 定义而不是靠约定,并在 [第 10 章 · 统计闸门与反自欺](10-statistics-honesty.md) 说的 `stack` 维度上把 overlay 的 PASS 与 alpha 的 PASS 分开记账。

**什么时候是过度设计**:变换只有一个、或它们不真的可交换时——强行统一形状会掩盖顺序依赖。

### Facade / Composite

**落点**:`SplicedCnSource`(`src/quant/data/sources/spliced_cn_src.py:35`)把"冻结的 jqdata 历史 + AkShare 的新尾巴"拼接收敛到一处,上层只看到一个 `DataSource`。

**面试点**:Facade 的价值不在"少写几行",在于**它把一个必然会出问题的接缝限制在了一个文件里**。两个 vendor 的拼接点是数据面最容易出错的地方(重叠区取谁、复权基准差异、时间戳口径),把它散在调用方等于把这个 bug 复制 N 份。

**什么时候是过度设计**:被封装的子系统只有一个调用方,且它本身就是稳定的。

### Repository

**落点**:`quant.vault`(`src/quant/vault.py:1`)——研究工件(因子值、策略净值、book 权重)统一按 `<root>/<kind>/<id>/` 存 parquet + `meta.json`,id 冲突拒写。

**为什么是纯文件而不是 DB**:可用 pandas/DuckDB 直查、可 rsync 到 fornax、可被隔离的 qlib 环境写入而不产生反向依赖。**这是"存储形态本身是一个架构决策"的例子**,完整论证在 [第 7 章 · 领域建模与架构治理](07-domain-modeling.md)。

### 依赖注入

**落点**:`WebhookSink.transport`(`src/quant/notify.py:108`,默认 `requests.post`)、`ConsoleSink.writer`(`src/quant/notify.py:64`,默认 loguru)。

**面试怎么被问**:「你怎么测一个会发 HTTP 的模块?」——答:「把 transport 做成默认参数注入,测试传一个记录调用的假函数。整个通知模块因此**零网络可测**,而生产代码路径与测试路径是同一条——不是 mock 了一个 patch 点,是接口本身就允许替换。」

**什么时候是过度设计**:依赖是纯函数、或替换点比被替换物还复杂时。

---

## 让非法状态不可表示

这是本章在面试里最加分的一节。核心命题一句话:**纪律写进类型 > 纪律写进文档 > 纪律靠人记**。

### 手法一 · Sealed constructor / capability token

问题:研究框架里的 `Confirmed`(双闸通过)是一个高价值状态。只要它是普通 dataclass,任何代码都能 `Confirmed(...)` 造一个出来——"伪造一个 PASS"是一行代码。

本仓的做法(`src/quant/experiment/_battery_seal.py:17`):

```python
_SEAL_SENTINEL = object()

class _Seal:
    __slots__ = ()
    def __init__(self, _token: object = None) -> None:
        if _token is not _SEAL_SENTINEL:
            raise TypeError("_Seal cannot be instantiated; the single mint capability is _SEAL")

_SEAL: Final = _Seal(_SEAL_SENTINEL)
```

`_Seal` 只能由模块内的哨兵构造,全世界只有一个实例 `_SEAL`。`Confirmed`(`src/quant/experiment/battery.py:161`)要求持有它,唯一的铸造点是 `certify_confirmed`(`src/quant/experiment/battery.py:177`),而它要求闸链全 PASS。

这张图回答:伪造一个 PASS 的每条路径分别被什么挡住。

```mermaid
flowchart TD
    R["StrategyResult 原始结果"] --> G{"闸链是否全 PASS"}
    G -->|否| X1["certify_confirmed 拒绝铸造"]
    G -->|是| M["certify_confirmed<br/>唯一铸造点"]
    M --> C["Confirmed 实例"]
    F1["直接调用 Confirmed 构造器"] --> X2["TypeError 不可伪造"]
    F2["自己 new 一个 _Seal"] --> X3["TypeError 哨兵不匹配"]
    F3["外部模块 import _battery_seal"] --> X4["import-linter protected 契约挂 CI"]
    F4["from battery import _SEAL 符号级绕过"] --> X5["AST 守卫测试挂"]
```

**三层防御各自的强度要说清**:构造器检查是运行期的;`protected` 契约(`.importlinter:93`)是模块级的、CI 强度;符号级的 `from … import _SEAL` 逃逸由 AST 守卫兜底(`tests/architecture/test_import_linter_contract.py:241`)。本仓的模块 docstring 自己写明这是 **CI 强度,不是编译器强度**——**能说出自己防线的强度边界,比声称"我们杜绝了这个问题"可信得多**。

### 手法二 · 品牌类型(branded type)

`HonestTrials = NewType("HonestTrials", int)`(`src/quant/experiment/battery.py:53`)。任何闸如果要收"诚实 N",签名写 `HonestTrials` 而不是 `int`——于是一个随手传进来的 `1` 通不过 mypy,唯一的合法来源是 `charge_batch`(`src/quant/experiment/battery.py:205`)从 batch size 铸造。

**这是把一条研究纪律编码进了类型**:多重检验的惩罚必须按真实搜索次数收费。历史上这条纪律被绕过过——overlay 闸在给了 benchmark 时**完全跳过**了 DSR 的 n_trials 折损。品牌类型让"传一个假的 N"从"没人注意到"变成"mypy 报错"。

`NewType` 在运行期是擦除的,零开销;它只在 mypy 里存在。**这是一个"静态检查换零运行成本"的干净取舍**。

### 手法三 · 必填字段

`CrossSectionalResult.realized_beta`(`src/quant/experiment/battery.py:150`)**无默认值、不允许 None**。

背景是一次真实的误判:三个横截面候选净 Sharpe 分别 −0.10 / −0.36 / −0.36,第一轮结论是"三个异象都死了"。后来做 beta 分解才发现实现 beta 在 −0.27 到 −0.49,每年拖累 3.8%–6.9%;按因果滚动 beta 中性重审后,毛 Sharpe 全部转正(+0.31 / +0.46 / +0.41)。**最终判决仍是 REJECT,但理由从"没有信号"变成了"量级不够 + 多重检验"——第一轮那个判决是无效的。**

修法不是"以后记得报 beta",是把它做成**没有默认值的必填字段**:忘记测量实现 beta 的代码**构造不出结果对象**。

**面试话术**:「我们踩过一次'构建死'——信号在,alpha 在,但组合构造带了没意识到的 beta 暴露。事后我们没有写规范,我们改了类型:那个结果对象的 `realized_beta` 是必填无默认字段。规范会被忘记,类型不会。」

### 通用命题

| 层级 | 例子 | 失效方式 |
| --- | --- | --- |
| **类型**(最强) | 必填字段、品牌类型、sealed 构造 | 只能被显式的 `type: ignore` 绕过,且在 diff 里看得见 |
| **CI 闸** | import-linter 契约、AST 守卫 | 可以被改配置绕过,但改动进 PR |
| **运行期校验** | `if not ok: raise` | 只在这条代码路径被执行时生效 |
| **文档 / 约定** | "记得报 beta" | 忙的时候第一个失效 |

**答法**:「我把纪律往上推一层:先问能不能让违规**写不出来**;不能就让它**在 CI 挂**;再不能才写运行期校验;文档是最后一档,我只用它解释理由,不用它承担执行。」

---

## 深模块 vs 浅模块

Ousterhout 的判据:一个模块的价值 = **它隐藏的复杂度 − 它的接口复杂度**。接口窄、实现厚 = 深模块 = 好。

| 类型 | 特征 | 本仓例 / 反例 |
| --- | --- | --- |
| **深模块** | 接口一两个方法,内部承担大量分支与状态 | `DecayMonitor`(`src/quant/experiment/decay_monitor.py:73`):一个 `evaluate` 出口,内部把 OOS Sharpe 衰减、live-vs-paper reconcile、incubation 三件事收成一个判决 |
| **浅模块** | 接口和实现一样宽,调用方仍要懂内部 | 典型是"参数透传层":每加一个功能就加一个参数,接口宽度与实现宽度同步增长 |
| **神接口** | 一个类什么都能做,方法几十个 | 它是浅模块的极端:调用方必须知道"哪些方法能一起用" |

### 抽象泄漏的四个识别信号

| 信号 | 说明 |
| --- | --- |
| 调用方出现 `isinstance` 或 `if backend == …` | 抽象没盖住差异 |
| 加一个实现要改上层 | 缝的位置错了 |
| 接口参数里出现只有某个实现才懂的名字 | 实现细节爬进了契约 |
| 文档里必须写"用 A 实现时要注意…" | 契约不完整,靠散文补 |

**面试怎么被问**:「你怎么判断一个类该不该拆?」——答:「不看行数,看接口。如果拆完之后**两边的接口加起来比原来那一个还宽**,那这个拆分是负收益——我把复杂度从实现里挪到了调用方眼前。」

---

## 过度设计的代价

### 三种明确不要加抽象的情况

| 情况 | 为什么 | 该做什么 |
| --- | --- | --- |
| 只有一个实现 | 抽象无法被验证——你不知道自己的接口是否真的通用 | 先写具体的,等第二个实现出现时再抽,那时你有两个数据点 |
| 变化方向未知 | 抽象锁定的是**一个**方向;方向猜错时,它比重复代码更难改 | 保留重复,等变化真的发生,它会告诉你轴在哪 |
| 抽象比重复更难改 | 三处相似代码改三次是线性的;一个错位的抽象要先改抽象再改三个调用方 | 比较"改抽象的成本"与"改 N 处的成本",不要默认前者小 |

### 三次法则的修正版

原版:同样的代码出现三次就抽出来。**这个规则会骗人**,因为它只数次数不看方向。

修正版:**第三次出现时,问的不是"重复了三次吗",是"这三次是不是沿同一条轴变化"。**

- 三处代码相同、且未来会**因为同一个原因**一起改 → 抽。
- 三处代码碰巧长得像、但会因为不同原因分别改 → **不抽**,抽了以后每次改动都要给抽象加一个开关,最终它会长成一个带七个布尔参数的函数。

**一句可复述的面试答法**:「重复不是问题,**耦合的重复**才是问题。判据是它们会不会一起变,不是它们长不长得一样。」

### 一个真实的反向案例

本仓的 `LiveEngine` reconcile-tick(日频)与 Nautilus `TradingNode`(分钟/秒/tick)一度并存。诱惑是"抽一个统一的执行引擎抽象"。判决是**不抽**:日频的形状(拉一次目标持仓、diff、发单、收工)本来就对,给它套一层事件循环是纯负收益。取而代之的是明确的生命周期——**冻新功能 → 建 parity 金样 → deprecate 删除**,终态统一到一个底座,而不是两套永久并存。这条路径的完整论证在 [第 7 章 · 领域建模与架构治理](07-domain-modeling.md) 的演化式架构一节。

---

## 考点密度表

| 考点 | 大厂 SDE | Quant Dev | 你要能说到的深度 |
| --- | :---: | :---: | --- |
| 抽象的判据(第二实现 + 上层无感) | ●●● | ●●● | 两条同时成立才抽;只满足一条时给显式选择点 |
| 扩展点的可证伪指标 | ●● | ●● | "加一个实现要动几行",并诚实指出登记那一行的取舍 |
| Protocol vs ABC | ●● | ●●● | 结构化 vs 名义;依赖方向;懒导入 optional extra |
| Template Method 钉不变量 | ●● | ●●● | 必填 `client_id` 让"忘传幂等键"写不出来 |
| Adapter 保住领域不变量 | ●● | ●●● | 截断重算 vs 缓存切片;后者让前视闸静默失效 |
| Registry 的多进程播种 | ● | ●●● | 子进程不继承父全局;可清空;幂等非覆盖 |
| Factory 挡住非法组合 | ●● | ●●● | 构造真实 broker 前校验 live-arming,fail-closed |
| Null Object 的适用边界 | ●● | ●● | 只用于旁路;判决链上必须 fail-closed |
| 让非法状态不可表示 | ●● | ●●● | sealed 构造 / 品牌类型 / 必填字段,及各自的强度边界 |
| 深模块 vs 浅模块 | ●●● | ●● | 隐藏复杂度 − 接口复杂度;抽象泄漏的四个信号 |
| 过度设计与三次法则 | ●●● | ●● | 修正版:看变化轴,不看重复次数 |
| 组合优于继承的**条件** | ●●● | ●● | 步骤顺序要变 → 组合;骨架固定要钉不变量 → 继承 |

## 本仓锚点

| 概念 | 代码位置 |
| --- | --- |
| `DataSource` ABC | `src/quant/data/base.py:49` |
| `fetch_bars` 抽象方法 | `src/quant/data/base.py:129` |
| 唯一 async 面 `stream_bars` | `src/quant/data/base.py:139` |
| `Factor` ABC | `src/quant/alpha/base.py:10` |
| `Factor.__call__` Template Method | `src/quant/alpha/base.py:18` |
| `Strategy` ABC 与双模式 | `src/quant/strategy/base.py:22`、`src/quant/strategy/base.py:48` |
| `BaseBroker` ABC | `src/quant/broker/base.py:15` |
| `market_buy` 强制 `client_id` | `src/quant/broker/base.py:79` |
| `BarStore` 纯 Protocol | `src/quant/data/storage/base.py:22` |
| `BacktestEngine` Protocol | `src/quant/backtest/engine.py:28` |
| `UniversePanel` Protocol | `src/quant/data/panel.py:51` |
| 策略接口 → `SignalFn` 适配(截断重算) | `src/quant/strategy/adapter.py:56` |
| 外部框架适配 `NautilusEngine` | `src/quant/backtest/nautilus_engine.py:59` |
| 数据源注册表 | `src/quant/data/registry.py:12` |
| 跨进程重播种 registry | `src/quant/alpha/library.py:338`、`src/quant/experiment/alpha_queue.py:229` |
| 表驱动工厂 `_SOURCE_BUILDERS` | `src/quant/data/ingest.py:35` |
| broker 路由工厂 + fail-closed | `src/quant/execution/broker_factory.py:78`、`src/quant/execution/broker_factory.py:68` |
| 角色工厂 `engine_for` | `src/quant/backtest/__init__.py:25` |
| `CostModel` Protocol + 5 实现 | `src/quant/backtest/costs.py:38` |
| `Protection` Protocol + 3 实现 | `src/quant/execution/protections.py:63` |
| Null Object | `src/quant/experiment/tracking.py:30`、`src/quant/experiment/decay_monitor.py:291` |
| 同形状可叠加的 `ConstructFn` | `src/quant/strategy/top_overlay.py:25` |
| Facade:两 vendor 拼接收敛 | `src/quant/data/sources/spliced_cn_src.py:35` |
| Repository:研究工件库 | `src/quant/vault.py:1` |
| 依赖注入(可测 transport) | `src/quant/notify.py:108`、`src/quant/notify.py:64` |
| Sealed constructor | `src/quant/experiment/_battery_seal.py:17` |
| 品牌类型 `HonestTrials` | `src/quant/experiment/battery.py:53` |
| 必填 `realized_beta` | `src/quant/experiment/battery.py:150` |
| 唯一铸造点 `certify_confirmed` | `src/quant/experiment/battery.py:177` |
| `protected` 契约锁死 seal | `.importlinter:93` |
| 符号级逃逸的 AST 守卫 | `tests/architecture/test_import_linter_contract.py:241` |
| 深模块:一个 `evaluate` 出口 | `src/quant/experiment/decay_monitor.py:73` |

## 一句话面试答法

| 问题 | 30 秒答法 |
| --- | --- |
| 「你怎么决定要不要抽一个接口?」 | 两条判据同时成立才抽:未来确实会有第二个实现,并且上层不该知道它们的差异。只满足第一条时我做显式选择点,不做抽象 |
| 「你们的扩展点设计得好吗?怎么证明?」 | 量化它:加一个数据源 = 一个子类 + 工厂表一行 + yaml 一行,上层零改动。这个数字如果是"改七个文件",说明缝切错位置了 |
| 「Protocol 和 ABC 怎么选?」 | 有默认实现要共享选 ABC;要给外部类型加契约、或想让实现方不依赖契约方,选 Protocol。我们的回测引擎是 Protocol,因为其中一个在 optional extra 里要懒导入 |
| 「适配器不就是转参数吗?」 | 大部分时候是。但两侧对调用时机的语义假设不同时,适配器要承担不变量——我们的策略适配器每次都在截断历史上重算,缓存版本会让前视检测闸静默失效 |
| 「怎么防止有人伪造一个通过状态?」 | 把它变成不可构造:结果类型要求一个只有闸链能铸造的 token,构造器拒绝其他调用方;再用 import-linter 的 protected 契约锁死谁能 import 那个模块,符号级绕过由 AST 守卫兜底 |
| 「怎么保证大家都记得报某个指标?」 | 不靠记。把它做成结果对象的必填无默认字段——忘记测量的代码构造不出结果。我们就是因为漏报实现 beta 误判过一整轮结论才这么改的 |
| 「什么时候不该加抽象?」 | 只有一个实现、变化方向未知、或者抽象比重复更难改。三次法则要看的是三次是否沿同一条轴变化,不是数到三 |
| 「全局注册表不是坏味道吗?」 | 是可变全局状态,所以它必须可清空、注册幂等非覆盖、且有明确的多进程播种协议。第三条最常漏,它表现成"本地对、并行错" |
| 「一个类该不该拆?」 | 不看行数看接口。拆完两边接口加起来比原来还宽,就是负收益——复杂度只是从实现挪到了调用方眼前 |

**继续读**:这些抽象为什么叫这些名字、命名冲突怎么产生错误判决、以及怎么用 CI 契约把架构规则变成可执行的,见 [第 7 章 · 领域建模与架构治理](07-domain-modeling.md);抽象在系统设计轮里怎么当场画出来见 [第 5 章 · 系统设计面试方法论](05-system-design.md);订单状态机与 broker 适配的领域细节见 [第 8 章 · 市场微结构与交易系统](08-market-microstructure.md);研究平台里这些缝的编排见 [第 9 章 · 研究基础设施](09-research-infra.md);闸门与不变量的统计侧见 [第 10 章 · 统计闸门与反自欺](10-statistics-honesty.md);fail-closed 与值班见 [第 11 章 · 生产工程与可靠性](11-production-engineering.md)。
